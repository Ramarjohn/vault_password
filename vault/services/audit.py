import hmac
import json
from hashlib import sha256

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from ..models import AuditLog


def _ip_from_request(request):
    if not request:
        return ''
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '')


def _user_agent_from_request(request):
    if not request:
        return ''
    return request.META.get('HTTP_USER_AGENT', '')


def _compute_entry_hash(payload: dict) -> str:
    secret = settings.AUDIT_LOG_SECRET
    if isinstance(secret, str):
        secret_bytes = secret.encode('utf-8')
    else:
        secret_bytes = secret
    data = json.dumps(payload, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hmac.new(secret_bytes, data, sha256).hexdigest()


def log_action(
    *,
    request=None,
    action: str,
    resource_type: str = '',
    resource_id: str = '',
    status: str = 'SUCCESS',
    metadata: dict | None = None,
    organization=None,
    user=None,
    username_snapshot: str | None = None,
):
    metadata = metadata or {}
    org = organization
    if not org and user and hasattr(user, 'profile'):
        org = user.profile.organization

    username = username_snapshot or (user.username if user else '')
    ip_address = _ip_from_request(request)
    user_agent = _user_agent_from_request(request)

    with transaction.atomic():
        last = (
            AuditLog.objects.select_for_update()
            .filter(organization=org)
            .order_by('-id')
            .first()
        )
        prev_hash = last.entry_hash if last else ''
        timestamp = timezone.now()
        payload = {
            'organization_id': org.id if org else None,
            'timestamp': timestamp.isoformat(),
            'user_id': user.id if user else None,
            'username': username,
            'action': action,
            'resource_type': resource_type,
            'resource_id': resource_id,
            'status': status,
            'metadata': metadata,
            'prev_hash': prev_hash,
            'ip_address': ip_address,
            'user_agent': user_agent,
        }
        entry_hash = _compute_entry_hash(payload)
        AuditLog.objects.create(
            organization=org,
            timestamp=timestamp,
            user=user,
            username_snapshot=username,
            action=action,
            resource_type=resource_type,
            resource_id=str(resource_id or ''),
            ip_address=ip_address,
            user_agent=user_agent,
            status=status,
            metadata=metadata,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )
