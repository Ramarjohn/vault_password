from django.contrib.auth.models import User
from rest_framework import serializers

from .models import (
    AccessRequest,
    AuditLog,
    Organization,
    PasswordEntry,
    PasswordVersion,
    Tag,
    UserProfile,
)
from .services.crypto import encrypt


def _normalize_tags(tags):
    if tags is None:
        return []
    if not isinstance(tags, list):
        raise serializers.ValidationError('tags must be a list of strings.')
    normalized = []
    for tag in tags:
        if not isinstance(tag, str):
            raise serializers.ValidationError('tags must be a list of strings.')
        cleaned = tag.strip()
        if not cleaned:
            continue
        if cleaned not in normalized:
            normalized.append(cleaned)
    return normalized


class OrganizationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organization
        fields = ['id', 'name', 'created_at']


class UserSerializer(serializers.ModelSerializer):
    role = serializers.ChoiceField(choices=UserProfile.ROLE_CHOICES, required=False)
    organization_id = serializers.IntegerField(source='profile.organization_id', read_only=True)
    organization_name = serializers.CharField(source='profile.organization.name', read_only=True)
    password = serializers.CharField(write_only=True, required=False)

    class Meta:
        model = User
        fields = ['id', 'username', 'password', 'is_active', 'role', 'organization_id', 'organization_name']

    def validate_username(self, value):
        qs = User.objects.filter(username=value)
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if qs.exists():
            raise serializers.ValidationError('username already exists.')
        return value

    def create(self, validated_data):
        organization = self.context.get('organization')
        if not organization:
            raise serializers.ValidationError('organization is required.')
        role = validated_data.pop('role', UserProfile.ROLE_USER)
        password = validated_data.pop('password', None)
        if not password:
            raise serializers.ValidationError('password is required.')
        user = User.objects.create_user(password=password, **validated_data)
        profile = user.profile
        profile.organization = organization
        profile.role = role
        profile.is_active = user.is_active
        profile.save()
        return user

    def update(self, instance, validated_data):
        role = validated_data.pop('role', None)
        password = validated_data.pop('password', None)
        if 'username' in validated_data:
            instance.username = validated_data['username']
        if 'is_active' in validated_data:
            instance.is_active = validated_data['is_active']
        if password:
            instance.set_password(password)
        instance.save()
        if role:
            profile = instance.profile
            profile.role = role
            profile.is_active = instance.is_active
            profile.save()
        return instance


class PasswordEntrySerializer(serializers.ModelSerializer):
    tags = serializers.SerializerMethodField()
    created_by = serializers.CharField(source='created_by.username', read_only=True)
    updated_by = serializers.CharField(source='updated_by.username', read_only=True)

    class Meta:
        model = PasswordEntry
        fields = [
            'id',
            'title',
            'username',
            'url',
            'notes',
            'category',
            'tags',
            'created_by',
            'updated_by',
            'created_at',
            'updated_at',
            'is_deleted',
        ]

    def get_tags(self, obj):
        return [tag.name for tag in obj.tags.all()]


class PasswordEntryCreateUpdateSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, required=False)
    tags = serializers.ListField(child=serializers.CharField(), required=False)

    class Meta:
        model = PasswordEntry
        fields = [
            'id',
            'title',
            'username',
            'url',
            'notes',
            'category',
            'password',
            'tags',
        ]

    def validate_tags(self, value):
        return _normalize_tags(value)

    def create(self, validated_data):
        request = self.context['request']
        organization = self.context.get('organization')
        if not organization:
            raise serializers.ValidationError('organization is required.')
        tags = validated_data.pop('tags', [])
        password = validated_data.pop('password', None)
        if not password:
            raise serializers.ValidationError('password is required.')

        encrypted_password = encrypt(password)
        entry = PasswordEntry.objects.create(
            organization=organization,
            encrypted_password=encrypted_password,
            created_by=request.user,
            updated_by=request.user,
            **validated_data,
        )

        _apply_tags(entry, organization, tags)
        PasswordVersion.objects.create(
            password_entry=entry,
            version_number=1,
            encrypted_password=encrypted_password,
            changed_by=request.user,
            metadata={'reason': 'initial'},
        )
        return entry

    def update(self, instance, validated_data):
        request = self.context['request']
        tags = validated_data.pop('tags', None)
        password = validated_data.pop('password', None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        if password:
            encrypted_password = encrypt(password)
            instance.encrypted_password = encrypted_password
            last_version = instance.versions.order_by('-version_number').first()
            next_version = (last_version.version_number + 1) if last_version else 1
            PasswordVersion.objects.create(
                password_entry=instance,
                version_number=next_version,
                encrypted_password=encrypted_password,
                changed_by=request.user,
                metadata={'reason': 'rotation'},
            )
        instance.updated_by = request.user
        instance.save()
        if tags is not None:
            _apply_tags(instance, instance.organization, tags)
        return instance

    def to_representation(self, instance):
        return PasswordEntrySerializer(instance, context=self.context).data


def _apply_tags(entry, organization, tags):
    names = _normalize_tags(tags)
    tag_objs = []
    for name in names:
        tag_obj, _ = Tag.objects.get_or_create(organization=organization, name=name)
        tag_objs.append(tag_obj)
    entry.tags.set(tag_objs)


class PasswordVersionSerializer(serializers.ModelSerializer):
    changed_by = serializers.CharField(source='changed_by.username', read_only=True)

    class Meta:
        model = PasswordVersion
        fields = ['id', 'version_number', 'changed_by', 'changed_at', 'metadata']


class AccessRequestSerializer(serializers.ModelSerializer):
    requested_by = serializers.CharField(source='requested_by.username', read_only=True)
    approved_by = serializers.CharField(source='approved_by.username', read_only=True)
    password_title = serializers.CharField(source='password_entry.title', read_only=True)

    class Meta:
        model = AccessRequest
        fields = [
            'id',
            'password_entry',
            'password_title',
            'requested_by',
            'approved_by',
            'reason',
            'status',
            'requested_at',
            'decided_at',
            'expires_at',
        ]
        read_only_fields = ['status', 'requested_at', 'decided_at', 'expires_at']


class AccessRequestCreateSerializer(serializers.ModelSerializer):
    class Meta:
        model = AccessRequest
        fields = ['id', 'password_entry', 'reason']

    def create(self, validated_data):
        request = self.context['request']
        organization = self.context.get('organization')
        if not organization:
            raise serializers.ValidationError('organization is required.')
        password_entry = validated_data['password_entry']
        if password_entry.organization_id != organization.id:
            raise serializers.ValidationError('Password entry not in organization.')
        if password_entry.is_deleted:
            raise serializers.ValidationError('Password entry has been deleted.')
        return AccessRequest.objects.create(
            organization=organization,
            requested_by=request.user,
            **validated_data,
        )


class AuditLogSerializer(serializers.ModelSerializer):
    user = serializers.CharField(source='user.username', read_only=True)
    organization = serializers.CharField(source='organization.name', read_only=True)

    class Meta:
        model = AuditLog
        fields = [
            'id',
            'timestamp',
            'organization',
            'user',
            'username_snapshot',
            'action',
            'resource_type',
            'resource_id',
            'ip_address',
            'user_agent',
            'status',
            'metadata',
            'prev_hash',
            'entry_hash',
        ]
        read_only_fields = fields
