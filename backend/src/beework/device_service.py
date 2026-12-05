"""Workbench device licence and certificate service (T-203/BC-01-A; PLAN 3.3 and the BC-01-A acceptance criteria).

The console is the only party that issues or revokes device certificates. Every tenant has its own certificate
authority, created on first use; its private key is stored under the tenant's data key (``model_secrets``) and never
leaves the service. A device sends a certificate signing request, so the device's private key never leaves the device
either. The subject of an issued certificate is chosen here; the subject in the request is ignored.
"""

import base64
import binascii
import hmac
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from cryptography import x509
from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from sqlalchemy import select
from sqlalchemy.orm import Session

from beework import device_task_service, model_secrets
from beework.api.conventions import ApiError
from beework.config import settings
from beework.models import AuditEvent
from beework.models.device_tasks import WorkbenchDevice
from beework.models.devices import DeviceCA, DeviceCertificate, DeviceLicense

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


def _reject(db: Session, tenant_id: UUID, user_id: UUID, status_code: int, code: str, detail: str, device=None):
    details = {'code': code}
    if device is not None:
        details['device_id'] = str(device.id)
    db.add(AuditEvent(
        tenant_id=tenant_id, actor_user_id=user_id, action='device.handshake_rejected', result='failure', details=details,
    ))
    db.commit()  # the refusal itself is evidence and must survive the error response
    raise ApiError(status_code, code, detail)


def client_certificate(db: Session, tenant_id: UUID, user_id: UUID, proxy_token: str | None, certificate_header: str | None):
    """The certificate the device proved it holds (055 A01). The TLS-terminating proxy asks the device for a client certificate, which
    makes the device sign the TLS handshake with its private key, and forwards the certificate with a shared secret. Nothing the
    caller puts in a request body counts: a certificate is public, so presenting its PEM proves nothing."""
    expected = settings.device_proxy_token
    if not expected:
        raise ApiError(503, 'device.mtls_not_configured', '设备双向认证未配置，握手不可用')
    if not proxy_token or not hmac.compare_digest(proxy_token.encode('utf-8'), expected.encode('utf-8')):
        _reject(db, tenant_id, user_id, 401, 'device.proxy_untrusted', '设备证书来源不可信')
    if not certificate_header:
        _reject(db, tenant_id, user_id, 401, 'device.client_cert_missing', '未出示设备证书（需要双向认证）')
    try:
        return x509.load_der_x509_certificate(base64.b64decode(certificate_header.strip(), validate=True))
    except (ValueError, TypeError, binascii.Error):
        _reject(db, tenant_id, user_id, 401, 'device.cert_invalid', '设备证书格式无效')


def handshake(db: Session, tenant_id: UUID, user_id: UUID, cert: x509.Certificate) -> tuple[DeviceCertificate, str]:
    """Second factor of the double authentication (AC-WB01-2): the signed-in user must present, over mutual TLS, a valid, unrevoked
    certificate of this tenant that was issued to that same user. Every refusal is audited. Returns the device and the token of its
    task channel; a revoked device never gets one."""
    fingerprint = cert.fingerprint(hashes.SHA256()).hex()
    device = db.scalar(select(DeviceCertificate).where(DeviceCertificate.fingerprint == fingerprint))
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
    if device.status == 'revoked':
        if device.disabled_reported_at is None:
            device.disabled_reported_at = now
        _reject(db, tenant_id, user_id, 401, 'device.revoked', '该设备已被吊销，已停用', device)
    if device.user_id != user_id:
        _reject(db, tenant_id, user_id, 403, 'device.user_mismatch', '当前用户未获授权使用此设备', device)
    first = device.last_handshake_at is None
    device.last_handshake_at = now
    if first:
        db.add(AuditEvent(
            tenant_id=tenant_id, actor_user_id=user_id, action='device.activated',
            details={'device_id': str(device.id), 'device_name': device.name},
        ))
    channel = db.get(WorkbenchDevice, device.id)
    if channel is None or channel.tenant_id != tenant_id or channel.status != 'active':
        _reject(db, tenant_id, user_id, 401, 'device.revoked', '设备通道已停用', device)
    token = device_task_service.rotate_device_token(db, channel, user_id)
    db.commit()
    return device, token
