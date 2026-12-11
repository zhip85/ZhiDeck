{{- define "zhideck.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "zhideck.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{- define "zhideck.labels" -}}
app.kubernetes.io/name: {{ include "zhideck.name" . }}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{- define "zhideck.selectorLabels" -}}
app.kubernetes.io/name: {{ include "zhideck.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "zhideck.image" -}}
{{- $image := .image -}}
{{- $registry := .root.Values.global.imageRegistry -}}
{{- if $registry -}}
{{- printf "%s/%s:%s" $registry $image.repository $image.tag -}}
{{- else -}}
{{- printf "%s:%s" $image.repository $image.tag -}}
{{- end -}}
{{- end -}}

{{- define "zhideck.secretName" -}}
{{- required "secrets.existingSecret is required" .Values.secrets.existingSecret -}}
{{- end -}}

{{- define "zhideck.configData" -}}
ENVIRONMENT: {{ .Values.config.environment | quote }}
REGION: {{ .Values.config.region | quote }}
APP_ORIGIN: {{ .Values.config.appOrigin | quote }}
PUBLIC_API_URL: {{ .Values.config.publicApiUrl | quote }}
VALKEY_URL: {{ .Values.config.valkeyUrl | quote }}
LITELLM_BASE_URL: {{ .Values.config.litellmBaseUrl | quote }}
KNOWLEDGE_ENGINE: {{ .Values.config.knowledgeEngine | quote }}
DIFY_BASE_URL: {{ .Values.config.difyBaseUrl | quote }}
LANGFUSE_HOST: {{ .Values.config.langfuseHost | quote }}
MAIL_TRANSPORT: {{ .Values.config.mailTransport | quote }}
MAIL_FROM: {{ .Values.config.mailFrom | quote }}
SMTP_HOST: {{ .Values.config.smtpHost | quote }}
SMTP_PORT: {{ .Values.config.smtpPort | quote }}
SMTP_USE_TLS: {{ .Values.config.smtpUseTls | quote }}
SMTP_USE_SSL: {{ .Values.config.smtpUseSsl | quote }}
OBJECT_STORE: {{ .Values.config.objectStore | quote }}
S3_ENDPOINT_URL: {{ .Values.config.s3EndpointUrl | quote }}
S3_BUCKET: {{ .Values.config.s3Bucket | quote }}
S3_REGION: {{ .Values.config.s3Region | quote }}
S3_ADDRESSING_STYLE: {{ .Values.config.s3AddressingStyle | quote }}
KMS_PROVIDER: {{ .Values.config.kmsProvider | quote }}
VAULT_ADDR: {{ .Values.config.vaultAddr | quote }}
VAULT_TRANSIT_KEY: {{ .Values.config.vaultTransitKey | quote }}
MALWARE_SCANNER: {{ .Values.config.malwareScanner | quote }}
CLAMD_HOST: {{ .Values.config.clamdHost | quote }}
CLAMD_PORT: {{ .Values.config.clamdPort | quote }}
SCAN_UNAVAILABLE: {{ .Values.config.scanUnavailable | quote }}
LOG_FORMAT: {{ .Values.config.logFormat | quote }}
METRICS_ENABLED: {{ .Values.config.metricsEnabled | quote }}
MULTI_TENANT_ENABLED: {{ .Values.config.multiTenantEnabled | quote }}
BILLING_ENABLED: {{ .Values.config.billingEnabled | quote }}
MCP_STDIO_ENABLED: {{ .Values.config.mcpStdioEnabled | quote }}
SINGLE_TENANT_NAME: {{ .Values.config.singleTenantName | quote }}
SINGLE_TENANT_SLUG: {{ .Values.config.singleTenantSlug | quote }}
INTERNAL_NETWORK_ALLOWLIST: {{ .Values.config.internalNetworkAllowlist | quote }}
CUSTOM_DOMAIN_TARGET: {{ .Values.config.customDomainTarget | quote }}
BOOTSTRAP_PLATFORM_ADMIN_NAME: {{ .Values.config.bootstrapPlatformAdminName | quote }}
BOOTSTRAP_ADMIN_EMAIL: {{ .Values.config.bootstrapTenantAdminEmail | quote }}
BOOTSTRAP_ADMIN_NAME: {{ .Values.config.bootstrapTenantAdminName | quote }}
AUTH_COOKIE_SECURE: "true"
{{- end -}}
