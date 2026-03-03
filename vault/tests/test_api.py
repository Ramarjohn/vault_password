from datetime import timedelta

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import RefreshToken

from vault.models import AccessRequest, AuditLog, Organization, UserProfile


TEST_KEY = Fernet.generate_key().decode('utf-8')


@override_settings(
    VAULT_ENCRYPTION_KEY=TEST_KEY,
    AUDIT_LOG_SECRET='test-secret',
    ACCESS_REQUEST_DEFAULT_EXPIRY_HOURS=1,
)
class VaultApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def _auth(self, user):
        refresh = RefreshToken.for_user(user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {refresh.access_token}')

    def _create_admin(self, org_name='Acme'):
        org = Organization.objects.create(name=org_name)
        user = User.objects.create_user(username='admin', password='pass1234')
        user.profile.organization = org
        user.profile.role = UserProfile.ROLE_ADMIN
        user.profile.save()
        return org, user

    def _create_user(self, org, username='alice'):
        user = User.objects.create_user(username=username, password='pass1234')
        user.profile.organization = org
        user.profile.role = UserProfile.ROLE_USER
        user.profile.save()
        return user

    def test_signup_and_login(self):
        res = self.client.post('/api/v1/auth/signup', {
            'username': 'owner',
            'password': 'pass1234',
            'organization_name': 'My Org',
        }, format='json')
        self.assertEqual(res.status_code, 201)
        self.assertIn('access', res.data)
        self.assertIn('refresh', res.data)

        res = self.client.post('/api/v1/auth/token', {
            'username': 'owner',
            'password': 'pass1234',
        }, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertIn('access', res.data)

    def test_password_create_and_reveal(self):
        org, admin = self._create_admin()
        self._auth(admin)

        res = self.client.post('/api/v1/passwords/', {
            'title': 'Prod DB',
            'username': 'root',
            'password': 'supersecret',
            'tags': ['db', 'prod'],
        }, format='json')
        self.assertEqual(res.status_code, 201)
        password_id = res.data['id']

        res = self.client.get('/api/v1/passwords/')
        self.assertEqual(res.status_code, 200)
        self.assertNotIn('password', res.data['results'][0])

        res = self.client.post(f'/api/v1/passwords/{password_id}/reveal/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['password'], 'supersecret')

    def test_access_request_flow_and_expiry(self):
        org, admin = self._create_admin('AccessOrg')
        user = self._create_user(org)

        self._auth(admin)
        res = self.client.post('/api/v1/passwords/', {
            'title': 'VPN',
            'username': 'vpn-user',
            'password': 'vpn-pass',
        }, format='json')
        self.assertEqual(res.status_code, 201)
        password_id = res.data['id']

        self._auth(user)
        res = self.client.post('/api/v1/access-requests/', {
            'password_entry': password_id,
            'reason': 'Need for support',
        }, format='json')
        self.assertEqual(res.status_code, 201)
        request_id = res.data['id']

        self._auth(admin)
        res = self.client.post(f'/api/v1/access-requests/{request_id}/approve/')
        self.assertEqual(res.status_code, 200)

        self._auth(user)
        res = self.client.post(f'/api/v1/passwords/{password_id}/reveal/')
        self.assertEqual(res.status_code, 200)

        access_request = AccessRequest.objects.get(id=request_id)
        access_request.expires_at = timezone.now() - timedelta(hours=1)
        access_request.status = AccessRequest.STATUS_APPROVED
        access_request.save()

        res = self.client.post(f'/api/v1/passwords/{password_id}/reveal/')
        self.assertEqual(res.status_code, 403)
        access_request.refresh_from_db()
        self.assertEqual(access_request.status, AccessRequest.STATUS_EXPIRED)

    def test_audit_log_hash_chain(self):
        org, admin = self._create_admin('AuditOrg')
        self._auth(admin)

        self.client.post('/api/v1/passwords/', {
            'title': 'Audit Entry',
            'username': 'audit',
            'password': 'audit-pass',
        }, format='json')
        logs = list(AuditLog.objects.filter(organization=org).order_by('timestamp'))
        self.assertTrue(len(logs) >= 1)
        self.assertTrue(logs[-1].entry_hash)
        if len(logs) >= 2:
            self.assertEqual(logs[1].prev_hash, logs[0].entry_hash)
