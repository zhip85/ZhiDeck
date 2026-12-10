"""Workbench device licence and certificate service (T-203/BC-01-A; PLAN 3.3 and the BC-01-A acceptance criteria).

The console is the only party that issues or revokes device certificates. Every tenant has its own certificate
authority, created on first use; its private key is stored under the tenant's data key (``model_secrets``) and never
leaves the service. A device sends a certificate signing request, so the device's private key never leaves the device
either. The subject of an issued certificate is chosen here; the subject in the request is ignored.
"""

import base64
import binascii
import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import jwt
from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from sqlalchemy import select
from sqlalchemy.orm import Session

from zhideck import (
    device_task_service,
    login_policy,
    login_security,
    model_secrets,
    totp,
    workbench_policy,
)
from zhideck.api.conventions import ApiError
from zhideck.config import settings
from zhideck.cross_end_service import revoke_confirmations
from zhideck.models import AuditEvent, Membership, User
from zhideck.models.device_tasks import WorkbenchDevice
from zhideck.models.devices import DeviceCA, DeviceCertificate, DeviceLicense
from zhideck.models.login_policy import UserMfa
from zhideck.security import DUMMY_PASSWORD_HASH, verify_password
from zhideck.workbench_release import UPGRADE_REQUIRED, VersionDecision, evaluate_client_version

CA_VALID_DAYS = 3650
BACKDATE = timedelta(minutes=5)  # tolerate small clock differences on the device


def aware(value: datetime | None) -> datetime | None:
    return value if value is None or value.tzinfo else value.replace(tzinfo=UTC)


def license_limit(db: Session, tenant_id: UUID) -> int:
    row = db.scalar(select(DeviceLicense).where(DeviceLicense.tenant_id == tenant_id))
    return row.device_limit if row is not None else 0


def active_count(db: Session, tenant_id: UUID) -> int:
    """Certificates that count against the quota: not revoked and not yet expired."""
    now = datetime.now(UTC)
    rows = db.scalars(
        select(DeviceCertificate.not_after).where(
            DeviceCertificate.tenant_id == tenant_id, DeviceCertificate.status == 'active',
        )
    )
    return sum(1 for not_after in rows if aware(not_after) > now)


def _name(tenant_id: UUID, common_name: str) -> x509.Name:
    return x509.Name([
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, f'BeeWork tenant {tenant_id}'),
        x509.NameAttribute(NameOID.COMMON_NAME, common_name),
    ])


def ensure_ca(db: Session, tenant_id: UUID) -> DeviceCA:
    """The tenant's CA, created on first use. Callers hold the tenant lock, so two requests cannot both create it."""
    row = db.scalar(select(DeviceCA).where(DeviceCA.tenant_id == tenant_id))
    if row is not None:
        return row
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(UTC)
    subject = _name(tenant_id, 'BeeWork Device CA')
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject).issuer_name(subject).public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - BACKDATE).not_valid_after(now + timedelta(days=CA_VALID_DAYS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, content_commitment=False, key_encipherment=False, data_encipherment=False,
                key_agreement=False, key_cert_sign=True, crl_sign=True, encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption(),
    ).decode('ascii')
    row = DeviceCA(
        tenant_id=tenant_id, cert_pem=cert.public_bytes(serialization.Encoding.PEM).decode('ascii'),
        encrypted_key=model_secrets.encrypt_secret(db, key_pem, tenant_id), not_after=cert.not_valid_after_utc,
    )
    db.add(row)
    db.flush()
    return row


def load_ca(db: Session, tenant_id: UUID):
    """``(ca_certificate, ca_private_key)`` of the tenant, creating the CA when it does not exist yet."""
    row = ensure_ca(db, tenant_id)
    cert = x509.load_pem_x509_certificate(row.cert_pem.encode('ascii'))
    try:
        key = serialization.load_pem_private_key(model_secrets.decrypt_secret(db, row.encrypted_key).encode('ascii'), password=None)
    except ValueError:
        raise ApiError(503, 'device.ca_unavailable', '设备签发密钥不可用，请检查密钥配置') from None
    return cert, key


def parse_csr(csr_pem: str) -> x509.CertificateSigningRequest:
    invalid = ApiError(400, 'device.csr_invalid', '设备证书请求无效：需要 PEM 格式、签名有效、RSA 2048 位以上或 P-256 / P-384 的 PKCS#10 请求')
    try:
        csr = x509.load_pem_x509_csr(csr_pem.encode('utf-8'))
        public_key = csr.public_key()
        signature_ok = csr.is_signature_valid
    except (ValueError, TypeError, UnsupportedAlgorithm):
        raise invalid from None
    if not signature_ok:
        raise invalid
    if isinstance(public_key, rsa.RSAPublicKey):
        if public_key.key_size < 2048:
            raise invalid
    elif isinstance(public_key, ec.EllipticCurvePublicKey):
        if public_key.curve.name not in ('secp256r1', 'secp384r1'):
            raise invalid
    else:
        raise invalid
    return csr


def issue(
    db: Session, tenant_id: UUID, *, name: str, user_id: UUID, csr_pem: str, validity_days: int, actor_id: UUID,
) -> tuple[DeviceCertificate, str, str]:
    """Sign the request and register the device. The caller holds the tenant lock and commits."""
    csr = parse_csr(csr_pem)
    limit, used = license_limit(db, tenant_id), active_count(db, tenant_id)
    if used >= limit:
        raise ApiError(
            409, 'device.license_exhausted',
            f'设备许可额度已用尽（已用 {used} / 额度 {limit}），请联系平台运营方调整额度',
        )
    ca_cert, ca_key = load_ca(db, tenant_id)
    device_id = uuid4()
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name(tenant_id, f'bw-device:{device_id}')).issuer_name(ca_cert.subject)
        .public_key(csr.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - BACKDATE).not_valid_after(now + timedelta(days=validity_days))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, content_commitment=False, key_encipherment=False, data_encipherment=False,
                key_agreement=False, key_cert_sign=False, crl_sign=False, encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH]), critical=False)
        .add_extension(
            x509.SubjectAlternativeName([x509.UniformResourceIdentifier(f'urn:beework:tenant:{tenant_id}:device:{device_id}')]),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    pem = cert.public_bytes(serialization.Encoding.PEM).decode('ascii')
    device = DeviceCertificate(
        id=device_id, tenant_id=tenant_id, user_id=user_id, name=name, serial=format(cert.serial_number, 'x'),
        fingerprint=cert.fingerprint(hashes.SHA256()).hex(), cert_pem=pem,
        not_before=cert.not_valid_before_utc, not_after=cert.not_valid_after_utc, status='active', issued_by=actor_id,
    )
    db.add(device)
    # The task channel knows the device under the same id (055 A02): revoking the certificate revokes the channel with it. It has
    # no token until a handshake with the certificate succeeds.
    db.add(WorkbenchDevice(id=device_id, tenant_id=tenant_id, user_id=user_id, name=name, status="active", token_hash=None))
    db.flush()
    return device, pem, ensure_ca(db, tenant_id).cert_pem


def _reject(db: Session, tenant_id: UUID, user_id: UUID | None, status_code: int, code: str, detail: str, device=None):
    details = {'code': code}
    if device is not None:
        details['device_id'] = str(device.id)
    db.add(AuditEvent(
        tenant_id=tenant_id, actor_user_id=user_id, action='device.handshake_rejected', result='failure', details=details,
    ))
    db.commit()  # the refusal itself is evidence and must survive the error response
    raise ApiError(status_code, code, detail)


def client_certificate(
    db: Session, tenant_id: UUID | None, user_id: UUID | None, proxy_token: str | None, certificate_header: str | None,
):
    """The certificate the device proved it holds (055 A01). The TLS-terminating proxy asks the device for a client certificate, which
    makes the device sign the TLS handshake with its private key, and forwards the certificate with a shared secret. Nothing the
    caller puts in a request body counts: a certificate is public, so presenting its PEM proves nothing."""
    def reject(code: str, detail: str):
        if tenant_id is None:
            raise ApiError(401, code, detail)
        _reject(db, tenant_id, user_id, 401, code, detail)

    expected = settings.device_proxy_token
    if not expected:
        raise ApiError(503, 'device.mtls_not_configured', '设备双向认证未配置，握手不可用')
    if not proxy_token or not hmac.compare_digest(proxy_token.encode('utf-8'), expected.encode('utf-8')):
        reject('device.proxy_untrusted', '设备证书来源不可信')
    if not certificate_header:
        reject('device.client_cert_missing', '未出示设备证书（需要双向认证）')
    try:
        return x509.load_der_x509_certificate(base64.b64decode(certificate_header.strip(), validate=True))
    except (ValueError, TypeError, binascii.Error):
        reject('device.cert_invalid', '设备证书格式无效')


def handshake(
    db: Session, tenant_id: UUID, user_id: UUID, cert: x509.Certificate, client_version: str,
) -> tuple[DeviceCertificate, str | None, VersionDecision]:
    """Second factor of the double authentication (AC-WB01-2): the signed-in user must present, over mutual TLS, a valid, unrevoked
    certificate of this tenant that was issued to that same user. Every refusal is audited. Returns the device and the token of its
    task channel; a revoked device never gets one."""
    from zhideck.api.common import lock_tenant

    # 059 A02: revoking takes this same lock and keeps it until its commit, so what is read below cannot go stale between the checks and
    # the token write. A handshake that starts after the revocation commit reads ``revoked`` and is refused. The rows are read again
    # under their own lock, bypassing anything this session loaded earlier.
    lock_tenant(db, tenant_id)
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    device = db.scalar(
        select(DeviceCertificate).where(DeviceCertificate.fingerprint == fingerprint).with_for_update()
        .execution_options(populate_existing=True)
    )
    if device is None:
        _reject(db, tenant_id, user_id, 401, 'device.cert_unknown', '设备证书未登记')
    if device.tenant_id != tenant_id:
        _reject(db, tenant_id, user_id, 404, 'not_found', '未找到指定资源')  # never reveal another tenant's device
    ca = db.scalar(select(DeviceCA).where(DeviceCA.tenant_id == tenant_id))
    try:
        if ca is None:
            raise ValueError('no certificate authority')
        cert.verify_directly_issued_by(x509.load_pem_x509_certificate(ca.cert_pem.encode('ascii')))
    except (ValueError, TypeError, InvalidSignature):
        _reject(db, tenant_id, user_id, 401, 'device.cert_invalid', '设备证书签名校验失败', device)
    now = datetime.now(UTC)
    if cert.not_valid_before_utc > now or cert.not_valid_after_utc < now:
        _reject(db, tenant_id, user_id, 401, 'device.cert_expired', '设备证书不在有效期内', device)
    if device.user_id != user_id:
        _reject(db, tenant_id, user_id, 403, 'device.user_mismatch', '当前用户未获授权使用此设备', device)
    if device.status == 'revoked':
        _reject(db, tenant_id, user_id, 401, 'device.revoked', '该设备已被吊销，已停用', device)
    version = evaluate_client_version(
        db, tenant_id=tenant_id, user_id=user_id, device_ref=str(device.id), client_version=client_version,
    )
    if version.decision == UPGRADE_REQUIRED:
        db.commit()
        return device, None, version
    first = device.last_handshake_at is None
    device.last_handshake_at = now
    if first:
        db.add(AuditEvent(
            tenant_id=tenant_id, actor_user_id=user_id, action='device.activated',
            details={'device_id': str(device.id), 'device_name': device.name},
        ))
    channel = db.scalar(
        select(WorkbenchDevice).where(WorkbenchDevice.id == device.id).with_for_update().execution_options(populate_existing=True)
    )
    if channel is None or channel.tenant_id != tenant_id or channel.status != 'active':
        _reject(db, tenant_id, user_id, 401, 'device.revoked', '设备通道已停用', device)
    token = device_task_service.rotate_device_token(db, channel, user_id)
    db.commit()
    return device, token, version


def report_disabled(db: Session, cert: x509.Certificate, device_id: UUID, disabled_at: datetime) -> None:
    """Record the first UI receipt for this revoked certificate. It cannot issue any grant."""
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    device = db.scalar(
        select(DeviceCertificate)
        .where(DeviceCertificate.id == device_id, DeviceCertificate.fingerprint == fingerprint)
        .with_for_update()
    )
    if device is None:
        raise ApiError(404, 'not_found', '未找到指定资源')
    now = datetime.now(UTC)
    if not cert.not_valid_before_utc <= now < cert.not_valid_after_utc:
        raise ApiError(401, 'device.cert_expired', '设备证书不在有效期内')
    if device.status != 'revoked':
        raise ApiError(403, 'device.not_revoked', '只有已吊销的设备可以上报停用')
    # Older versions also set the timestamp on handshake refusal. Only a receipt audit proves the UI reported.
    if device.disabled_reported_at is not None and db.scalar(
        select(AuditEvent.id).where(
            AuditEvent.tenant_id == device.tenant_id,
            AuditEvent.action == 'device.disabled_reported',
            AuditEvent.details['device_id'].as_string() == str(device.id),
        ).limit(1)
    ) is not None:
        return
    device.disabled_reported_at = now
    db.add(AuditEvent(
        tenant_id=device.tenant_id, actor_user_id=device.user_id, action='device.disabled_reported',
        details={
            'device_id': str(device.id), 'revoked_at': aware(device.revoked_at).isoformat(),
            'client_disabled_at': disabled_at.isoformat(), 'received_at': now.isoformat(),
        },
    ))
    db.commit()


# -- revoking (059 A02) ----------------------------------------------------------------------------------------------


def revoke(db: Session, device: DeviceCertificate, *, actor_user_id: UUID, reason: str | None) -> tuple[int, int]:
    """Revoke the certificate and, in the same transaction, its task channel. Returns ``(tasks closed, confirmations revoked)``.

    The caller holds the tenant lock and the certificate row lock, and commits. The handshake takes the same tenant lock before it reads
    anything, so a handshake either finished before this transaction (and the token it wrote is cleared here) or starts after the
    commit and sees ``revoked``. Nothing can write a token between the revocation and its commit."""
    now = datetime.now(UTC)
    device.status, device.revoked_at, device.revoked_by = 'revoked', now, actor_user_id
    device.revoke_reason = (reason or '').strip() or None
    channel = db.scalar(
        select(WorkbenchDevice).where(WorkbenchDevice.id == device.id).with_for_update().execution_options(populate_existing=True)
    )
    tasks_closed = 0
    if channel is not None and channel.tenant_id == device.tenant_id:
        tasks_closed = device_task_service.revoke_device(db, channel, actor_user_id, now)
    confirmations_revoked = revoke_confirmations(
        db, tenant_id=device.tenant_id, reason='device_revoked', actor_user_id=actor_user_id, device_id=device.id,
    )
    # Record snapshot revocation for the next reconnect.
    grants_withdrawn = workbench_policy.revoke_device_grants(
        db, device.tenant_id, device.id, actor_user_id=actor_user_id, reason='device_revoked',
    )
    db.add(AuditEvent(
        tenant_id=device.tenant_id, actor_user_id=actor_user_id, target_user_id=device.user_id, action='device.revoked',
        details={
            'device_id': str(device.id), 'device_name': device.name, 'revoked_at': now.isoformat(),
            'tasks_closed': str(tasks_closed), 'confirmations_revoked': str(confirmations_revoked),
            'grants_withdrawn': str(grants_withdrawn),
            **({'reason': device.revoke_reason} if device.revoke_reason else {}),
        },
    ))
    return tasks_closed, confirmations_revoked


# -- sign-in identity of the device domain (059 A01) ---------------------------------------------------------------------

LOGIN_TICKET_MINUTES = 2


def _ticket_key() -> bytes:
    return hashlib.sha256(b'beework-device-login-ticket:' + settings.auth_secret.encode('utf-8')).digest()


def issue_login_ticket(user_id: UUID, tenant_id: UUID) -> str:
    """A short-lived proof that this user signed in on the device domain for this tenant. It is not a portal session and no cookie
    carries it: the device domain has no portal cookies. It only opens the handshake, which still needs the client certificate."""
    now = int(datetime.now(UTC).timestamp())
    claims = {
        'typ': 'device_login', 'sub': str(user_id), 'tid': str(tenant_id), 'iat': now,
        'exp': now + LOGIN_TICKET_MINUTES * 60, 'jti': secrets.token_urlsafe(8),
    }
    return jwt.encode(claims, _ticket_key(), algorithm='HS256')


def read_login_ticket(token: str | None) -> tuple[UUID, UUID]:
    """``(user_id, tenant_id)`` of a valid ticket; 401 otherwise."""
    if token:
        try:
            claims = jwt.decode(token, _ticket_key(), algorithms=['HS256'])
            if claims.get('typ') == 'device_login':
                return UUID(claims['sub']), UUID(claims['tid'])
        except (jwt.InvalidTokenError, KeyError, ValueError):
            pass
    raise ApiError(401, 'device.login_required', '请先在设备端登录（登录凭据缺失、无效或已过期）')


def authenticate_login(db: Session, email: str, password: str, mfa_code: str | None, ip: str | None) -> User:
    """The same checks as the portal sign-in (throttling and lock-out, password, forced SSO, two-step code, restricted accounts), but
    nothing is set up on the caller: no session, no cookie. The caller commits."""
    from zhideck.api.common import record_user_activity

    email = email.strip().lower()
    login_security.ensure_not_throttled(db, ip=ip, email=email)
    user = db.scalar(select(User).where(User.email == email))
    password_ok = verify_password(password, user.password_hash if user else DUMMY_PASSWORD_HASH)  # also for unknown emails: same cost
    if not user or not user.is_active or not password_ok:
        if user and user.is_active:
            record_user_activity(db, user, 'auth.login_failed', result='failure', details={'email': email})
        locked = login_security.record_failure(db, ip=ip, email=email, user=user if user and user.is_active else None)
        db.commit()
        if locked is not None:
            raise locked
        raise ApiError(401, 'device.login_failed', '邮箱或密码不正确')
    for membership in db.scalars(select(Membership).where(Membership.user_id == user.id, Membership.status == 'active')):
        if login_policy.get_policy(db, membership.tenant_id).enforce_sso and membership.role != 'tenant_admin':
            raise ApiError(403, 'auth.sso_required', '企业要求通过单点登录（SSO）登录，设备端暂不支持密码登录')
    if login_policy.has_mfa(db, user):
        mfa = db.get(UserMfa, user.id)
        if not mfa_code:
            raise ApiError(401, 'device.mfa_required', '该账号已开启两步验证，请提供验证码')
        step = totp.verify(login_policy.mfa_secret(mfa), mfa_code, mfa.last_used_step)
        if step is None:
            record_user_activity(db, user, 'auth.mfa_failed', result='failure', details={'email': user.email})
            locked = login_security.record_failure(db, ip=ip, email=email, user=user)
            db.commit()
            if locked is not None:
                raise locked
            raise ApiError(401, 'auth.mfa_invalid', '验证码不正确')
        mfa.last_used_step = step  # a code cannot be replayed
    if login_policy.restriction_of(db, user):
        raise ApiError(403, 'auth.restricted', '请先在门户完成账号安全设置（两步验证或修改过期密码）')
    login_security.record_success(db, email=email)
    return user
