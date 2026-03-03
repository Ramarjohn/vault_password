from django.urls import include, path
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    AccessRequestViewSet,
    AuditLogViewSet,
    LogoutView,
    MeView,
    OrganizationViewSet,
    PasswordEntryViewSet,
    SignupView,
    TokenView,
    UserViewSet,
)

router = DefaultRouter()
router.register(r'orgs', OrganizationViewSet, basename='org')
router.register(r'users', UserViewSet, basename='user')
router.register(r'passwords', PasswordEntryViewSet, basename='password')
router.register(r'access-requests', AccessRequestViewSet, basename='access-request')
router.register(r'audit-logs', AuditLogViewSet, basename='audit-log')

urlpatterns = [
    path('auth/signup', SignupView.as_view()),
    path('auth/token', TokenView.as_view()),
    path('auth/token/refresh', TokenRefreshView.as_view()),
    path('auth/logout', LogoutView.as_view()),
    path('auth/me', MeView.as_view()),
    path('', include(router.urls)),
]
