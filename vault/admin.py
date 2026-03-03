from django.contrib import admin

from .models import AccessRequest, AuditLog, Organization, PasswordEntry, PasswordVersion, Tag, UserProfile


@admin.register(Organization)
class OrganizationAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'created_at')
    search_fields = ('name',)


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ('id', 'user', 'organization', 'role', 'is_active', 'created_at')
    list_filter = ('role', 'is_active')
    search_fields = ('user__username',)


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ('id', 'name', 'organization')
    search_fields = ('name',)


@admin.register(PasswordEntry)
class PasswordEntryAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'organization', 'is_deleted', 'created_at')
    list_filter = ('is_deleted', 'organization')
    search_fields = ('title', 'username', 'url')


@admin.register(PasswordVersion)
class PasswordVersionAdmin(admin.ModelAdmin):
    list_display = ('id', 'password_entry', 'version_number', 'changed_at', 'changed_by')


@admin.register(AccessRequest)
class AccessRequestAdmin(admin.ModelAdmin):
    list_display = ('id', 'password_entry', 'requested_by', 'status', 'requested_at', 'expires_at')
    list_filter = ('status',)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('id', 'timestamp', 'organization', 'action', 'status', 'user')
    list_filter = ('action', 'status')
    search_fields = ('username_snapshot', 'resource_id')
    readonly_fields = ('entry_hash', 'prev_hash')
