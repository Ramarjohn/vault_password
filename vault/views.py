from datetime import timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from .models import AccessRequest, AuditLog, Organization, PasswordEntry, UserProfile
from .permissions import (
    IsAdminOrSuperUser,
    IsAuditorOrAdminOrSuperUser,
    IsNotAuditor,
    IsSuperUser,
    IsUserRole,
)
from .serializers import (
    AccessRequestCreateSerializer,
    AccessRequestSerializer,
    AuditLogSerializer,
    OrganizationSerializer,
    PasswordEntryCreateUpdateSerializer,
    PasswordEntrySerializer,
    PasswordVersionSerializer,
    UserSerializer,
)
from .services.audit import log_action
from .services.crypto import decrypt


def get_request_organization(request):
    if request.user and request.user.is_superuser:
        org_id = request.query_params.get('org_id') or request.data.get('org_id')
        if org_id:
            try:
                return Organization.objects.get(id=org_id)
            except Organization.DoesNotExist as exc:
                raise ValidationError({'org_id': 'Organization not found.'}) from exc
        return None
    profile = getattr(request.user, 'profile', None)
    return profile.organization if profile else None


class SignupView(APIView):
    permission_classes = [permissions.AllowAny]

    def post(self, request):
        username = request.data.get('username')
        password = request.data.get('password')
        org_name = request.data.get('organization_name') or request.data.get('org_name')

        if not username or not password or not org_name:
            return Response(
                {'detail': 'username, password, organization_name are required'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if User.objects.filter(username=username).exists():
            return Response({'detail': 'username already exists'}, status=status.HTTP_400_BAD_REQUEST)
        if Organization.objects.filter(name=org_name).exists():
            return Response({'detail': 'organization_name already exists'}, status=status.HTTP_400_BAD_REQUEST)

        with transaction.atomic():
            organization = Organization.objects.create(name=org_name)
            user = User.objects.create_user(username=username, password=password)
            profile = user.profile
            profile.organization = organization
            profile.role = UserProfile.ROLE_ADMIN
            profile.save()

        refresh = RefreshToken.for_user(user)
        log_action(
            request=request,
            action='SIGNUP',
            resource_type='Organization',
            resource_id=str(organization.id),
            user=user,
            status='SUCCESS',
        )
        return Response(
            {
                'access': str(refresh.access_token),
                'refresh': str(refresh),
                'organization_id': organization.id,
                'organization_name': organization.name,
                'role': profile.role,
            },
            status=status.HTTP_201_CREATED,
        )


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        return token


class TokenView(TokenObtainPairView):
    serializer_class = CustomTokenObtainPairSerializer
    throttle_scope = 'login'
    permission_classes = [permissions.AllowAny]

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        try:
            serializer.is_valid(raise_exception=True)
        except Exception:
            log_action(
                request=request,
                action='LOGIN',
                resource_type='User',
                resource_id='',
                status='FAIL',
                metadata={'username': request.data.get('username', '')},
                username_snapshot=request.data.get('username', ''),
            )
            raise
        user = serializer.user
        log_action(
            request=request,
            action='LOGIN',
            resource_type='User',
            resource_id=str(user.id),
            status='SUCCESS',
            user=user,
        )
        return Response(serializer.validated_data, status=status.HTTP_200_OK)


class LogoutView(APIView):
    def post(self, request):
        refresh_token = request.data.get('refresh')
        if not refresh_token:
            return Response({'detail': 'refresh token required'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            token = RefreshToken(refresh_token)
            token.blacklist()
        except TokenError:
            return Response({'detail': 'invalid token'}, status=status.HTTP_400_BAD_REQUEST)

        log_action(
            request=request,
            action='LOGOUT',
            resource_type='User',
            resource_id=str(request.user.id),
            status='SUCCESS',
            user=request.user,
        )
        return Response({'detail': 'logged out'})


class MeView(APIView):
    def get(self, request):
        profile = getattr(request.user, 'profile', None)
        org = profile.organization if profile else None
        return Response(
            {
                'username': request.user.username,
                'is_superuser': request.user.is_superuser,
                'role': profile.role if profile else None,
                'organization_id': org.id if org else None,
                'organization_name': org.name if org else None,
            }
        )


class OrganizationViewSet(viewsets.ModelViewSet):
    queryset = Organization.objects.all()
    serializer_class = OrganizationSerializer
    permission_classes = [IsSuperUser]


class UserViewSet(viewsets.ModelViewSet):
    serializer_class = UserSerializer
    permission_classes = [IsAdminOrSuperUser]

    def get_queryset(self):
        qs = User.objects.select_related('profile', 'profile__organization').order_by('id')
        if self.request.user.is_superuser:
            org = get_request_organization(self.request)
            return qs.filter(profile__organization=org) if org else qs
        org = get_request_organization(self.request)
        return qs.filter(profile__organization=org) if org else qs.none()

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['organization'] = get_request_organization(self.request)
        return context

    def perform_create(self, serializer):
        org = get_request_organization(self.request)
        if not org:
            raise ValidationError({'org_id': 'organization required for user creation'})
        user = serializer.save()
        log_action(
            request=self.request,
            action='USER_CREATED',
            resource_type='User',
            resource_id=str(user.id),
            user=self.request.user,
            metadata={'username': user.username, 'role': user.profile.role},
        )

    def perform_update(self, serializer):
        user = serializer.save()
        log_action(
            request=self.request,
            action='USER_UPDATED',
            resource_type='User',
            resource_id=str(user.id),
            user=self.request.user,
            metadata={'username': user.username, 'role': user.profile.role, 'is_active': user.is_active},
        )

    def destroy(self, request, *args, **kwargs):
        user = self.get_object()
        user.is_active = False
        user.save()
        profile = getattr(user, 'profile', None)
        if profile:
            profile.is_active = False
            profile.save()
        log_action(
            request=request,
            action='USER_DEACTIVATED',
            resource_type='User',
            resource_id=str(user.id),
            user=request.user,
            metadata={'username': user.username},
        )
        return Response({'detail': 'deactivated'}, status=status.HTTP_200_OK)


class PasswordEntryViewSet(viewsets.ModelViewSet):
    queryset = PasswordEntry.objects.all().prefetch_related('tags')
    serializer_class = PasswordEntrySerializer
    search_fields = ['title', 'username', 'url', 'notes', 'category', 'tags__name']
    filterset_fields = ['category', 'is_deleted']
    ordering_fields = ['created_at', 'updated_at', 'title', 'category']

    def get_permissions(self):
        if self.action in {'create', 'update', 'partial_update', 'destroy'}:
            return [IsAdminOrSuperUser()]
        return [IsNotAuditor()]

    def get_queryset(self):
        org = get_request_organization(self.request)
        if not org:
            return PasswordEntry.objects.none()
        qs = PasswordEntry.objects.filter(organization=org).prefetch_related('tags')
        if 'is_deleted' not in self.request.query_params:
            qs = qs.filter(is_deleted=False)
        tags = self.request.query_params.get('tags')
        if tags:
            tag_list = [tag.strip() for tag in tags.split(',') if tag.strip()]
            if tag_list:
                qs = qs.filter(tags__name__in=tag_list).distinct()
        return qs

    def get_serializer_class(self):
        if self.action in {'create', 'update', 'partial_update'}:
            return PasswordEntryCreateUpdateSerializer
        return PasswordEntrySerializer

    def get_serializer_context(self):
        context = super().get_serializer_context()
        context['organization'] = get_request_organization(self.request)
        return context

    def perform_create(self, serializer):
        entry = serializer.save()
        log_action(
            request=self.request,
            action='PASSWORD_CREATED',
            resource_type='PasswordEntry',
            resource_id=str(entry.id),
            user=self.request.user,
            metadata={'title': entry.title},
        )

    def perform_update(self, serializer):
        entry = serializer.save()
        log_action(
            request=self.request,
            action='PASSWORD_UPDATED',
            resource_type='PasswordEntry',
            resource_id=str(entry.id),
            user=self.request.user,
            metadata={'title': entry.title},
        )

    def perform_destroy(self, instance):
        instance.is_deleted = True
        instance.deleted_at = timezone.now()
        instance.deleted_by = self.request.user
        instance.save()
        log_action(
            request=self.request,
            action='PASSWORD_DELETED',
            resource_type='PasswordEntry',
            resource_id=str(instance.id),
            user=self.request.user,
            metadata={'title': instance.title},
        )

    @action(detail=True, methods=['post'])
    def reveal(self, request, pk=None):
        entry = self.get_object()
        profile = getattr(request.user, 'profile', None)
        if not profile and not request.user.is_superuser:
            return Response({'detail': 'Forbidden'}, status=status.HTTP_403_FORBIDDEN)
        if request.user.is_superuser or profile.role == UserProfile.ROLE_ADMIN:
            plaintext = decrypt(entry.encrypted_password)
            log_action(
                request=request,
                action='PASSWORD_ACCESSED',
                resource_type='PasswordEntry',
                resource_id=str(entry.id),
                user=request.user,
                metadata={'title': entry.title},
            )
            return Response({'password': plaintext})
        if profile.role == UserProfile.ROLE_AUDITOR:
            log_action(
                request=request,
                action='PASSWORD_ACCESSED',
                resource_type='PasswordEntry',
                resource_id=str(entry.id),
                user=request.user,
                status='DENIED',
                metadata={'reason': 'auditor_role'},
            )
            return Response({'detail': 'Forbidden'}, status=status.HTTP_403_FORBIDDEN)

        access = (
            AccessRequest.objects.filter(
                password_entry=entry,
                requested_by=request.user,
                status=AccessRequest.STATUS_APPROVED,
            )
            .order_by('-decided_at')
            .first()
        )
        if not access:
            log_action(
                request=request,
                action='PASSWORD_ACCESSED',
                resource_type='PasswordEntry',
                resource_id=str(entry.id),
                user=request.user,
                status='DENIED',
                metadata={'reason': 'no_approval'},
            )
            return Response({'detail': 'Access not approved'}, status=status.HTTP_403_FORBIDDEN)
        if access.expires_at and access.expires_at < timezone.now():
            access.status = AccessRequest.STATUS_EXPIRED
            access.save(update_fields=['status'])
            log_action(
                request=request,
                action='PASSWORD_ACCESSED',
                resource_type='PasswordEntry',
                resource_id=str(entry.id),
                user=request.user,
                status='DENIED',
                metadata={'reason': 'approval_expired'},
            )
            return Response({'detail': 'Access expired'}, status=status.HTTP_403_FORBIDDEN)

        plaintext = decrypt(entry.encrypted_password)
        log_action(
            request=request,
            action='PASSWORD_ACCESSED',
            resource_type='PasswordEntry',
            resource_id=str(entry.id),
            user=request.user,
            metadata={'title': entry.title, 'access_request_id': access.id},
        )
        return Response({'password': plaintext})

    @action(detail=True, methods=['get'])
    def versions(self, request, pk=None):
        entry = self.get_object()
        versions = entry.versions.order_by('-version_number')
        serializer = PasswordVersionSerializer(versions, many=True)
        return Response(serializer.data)


class AccessRequestViewSet(viewsets.GenericViewSet):
    queryset = AccessRequest.objects.select_related('password_entry', 'requested_by', 'approved_by')
    serializer_class = AccessRequestSerializer

    def get_permissions(self):
        if self.action == 'create':
            return [IsUserRole()]
        if self.action in {'approve', 'reject'}:
            return [IsAdminOrSuperUser()]
        return [IsNotAuditor()]

    def get_queryset(self):
        qs = AccessRequest.objects.select_related('password_entry', 'requested_by', 'approved_by')
        user = self.request.user
        if user.is_superuser:
            org = get_request_organization(self.request)
            return qs.filter(organization=org) if org else qs
        profile = getattr(user, 'profile', None)
        if not profile:
            return qs.none()
        if profile.role == UserProfile.ROLE_ADMIN:
            return qs.filter(organization=profile.organization)
        return qs.filter(requested_by=user)

    def list(self, request):
        now = timezone.now()
        self.get_queryset().filter(
            status=AccessRequest.STATUS_APPROVED,
            expires_at__lt=now,
        ).update(status=AccessRequest.STATUS_EXPIRED)
        queryset = self.get_queryset()
        page = self.paginate_queryset(queryset)
        if page is not None:
            serializer = AccessRequestSerializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        serializer = AccessRequestSerializer(queryset, many=True)
        return Response(serializer.data)

    def create(self, request):
        serializer = AccessRequestCreateSerializer(data=request.data, context={
            'request': request,
            'organization': get_request_organization(request),
        })
        serializer.is_valid(raise_exception=True)
        access_request = serializer.save()
        log_action(
            request=request,
            action='ACCESS_REQUEST',
            resource_type='PasswordEntry',
            resource_id=str(access_request.password_entry_id),
            user=request.user,
            metadata={'request_id': access_request.id},
        )
        return Response(AccessRequestSerializer(access_request).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        access_request = self.get_object()
        if access_request.status != AccessRequest.STATUS_PENDING:
            return Response({'detail': 'Request already processed'}, status=status.HTTP_400_BAD_REQUEST)
        access_request.status = AccessRequest.STATUS_APPROVED
        access_request.decided_at = timezone.now()
        access_request.approved_by = request.user
        expiry_hours = request.data.get('expires_in_hours') or request.data.get('expires_in')
        if expiry_hours is None:
            hours = settings.ACCESS_REQUEST_DEFAULT_EXPIRY_HOURS
        else:
            try:
                hours = int(expiry_hours)
            except ValueError:
                return Response({'detail': 'expires_in_hours must be an integer'}, status=status.HTTP_400_BAD_REQUEST)
        access_request.expires_at = access_request.decided_at + timedelta(hours=hours)
        access_request.save()
        log_action(
            request=request,
            action='ACCESS_APPROVED',
            resource_type='AccessRequest',
            resource_id=str(access_request.id),
            user=request.user,
            metadata={'password_entry_id': access_request.password_entry_id, 'expires_at': access_request.expires_at.isoformat()},
        )
        return Response(AccessRequestSerializer(access_request).data)

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        access_request = self.get_object()
        if access_request.status != AccessRequest.STATUS_PENDING:
            return Response({'detail': 'Request already processed'}, status=status.HTTP_400_BAD_REQUEST)
        access_request.status = AccessRequest.STATUS_REJECTED
        access_request.decided_at = timezone.now()
        access_request.approved_by = request.user
        access_request.save()
        log_action(
            request=request,
            action='ACCESS_REJECTED',
            resource_type='AccessRequest',
            resource_id=str(access_request.id),
            user=request.user,
            metadata={'password_entry_id': access_request.password_entry_id},
        )
        return Response(AccessRequestSerializer(access_request).data)


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = AuditLog.objects.all()
    serializer_class = AuditLogSerializer
    permission_classes = [IsAuditorOrAdminOrSuperUser]

    def get_queryset(self):
        qs = AuditLog.objects.all()
        if self.request.user.is_superuser:
            org = get_request_organization(self.request)
            return qs.filter(organization=org) if org else qs
        org = get_request_organization(self.request)
        return qs.filter(organization=org) if org else qs.none()
