{{/*
Expand the name of the chart.
*/}}
{{- define "kestrel.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Create a default fully qualified app name.
If release name contains chart name it will be used as a full name.
*/}}
{{- define "kestrel.fullname" -}}
{{- if .Values.fullnameOverride }}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- $name := default .Chart.Name .Values.nameOverride }}
{{- if contains $name .Release.Name }}
{{- .Release.Name | trunc 63 | trimSuffix "-" }}
{{- else }}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" }}
{{- end }}
{{- end }}
{{- end }}

{{/*
Component-qualified resource name (e.g. kestrel-api, kestrel-mcp, kestrel-ui, kestrel-postgres).
Usage: include "kestrel.componentFullname" (dict "ctx" . "component" "api")
*/}}
{{- define "kestrel.componentFullname" -}}
{{- $base := include "kestrel.fullname" .ctx -}}
{{- printf "%s-%s" $base .component | trunc 63 | trimSuffix "-" -}}
{{- end }}

{{/*
Create chart name and version as used by the chart label.
*/}}
{{- define "kestrel.chart" -}}
{{- printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
{{- end }}

{{/*
Common labels.
*/}}
{{- define "kestrel.labels" -}}
helm.sh/chart: {{ include "kestrel.chart" . }}
app.kubernetes.io/part-of: {{ include "kestrel.name" . }}
{{- if .Chart.AppVersion }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
{{- end }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end }}

{{/*
Selector labels for a specific component.
Usage: include "kestrel.selectorLabels" (dict "ctx" . "component" "api")
*/}}
{{- define "kestrel.selectorLabels" -}}
app.kubernetes.io/name: {{ include "kestrel.name" .ctx }}
app.kubernetes.io/instance: {{ .ctx.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end }}

{{/*
Full labels for a specific component.
Usage: include "kestrel.componentLabels" (dict "ctx" . "component" "api")
*/}}
{{- define "kestrel.componentLabels" -}}
{{ include "kestrel.labels" .ctx }}
{{ include "kestrel.selectorLabels" . }}
{{- end }}

{{/*
Secret name holding DATABASE_URL (and Postgres credentials when postgres.enabled is true).
*/}}
{{- define "kestrel.databaseSecretName" -}}
{{- if .Values.databaseSecret.existingSecret -}}
{{- .Values.databaseSecret.existingSecret -}}
{{- else -}}
{{- include "kestrel.componentFullname" (dict "ctx" . "component" "db") -}}
{{- end -}}
{{- end }}

{{/*
Computed DATABASE_URL for asyncpg.
*/}}
{{- define "kestrel.databaseUrl" -}}
{{- if .Values.postgres.enabled -}}
{{- $pgHost := include "kestrel.componentFullname" (dict "ctx" . "component" "postgres") -}}
{{- printf "postgresql+asyncpg://%s:%s@%s:%v/%s" .Values.postgres.user .Values.postgres.password $pgHost .Values.postgres.port .Values.postgres.database -}}
{{- else -}}
{{- .Values.externalDatabaseUrl -}}
{{- end -}}
{{- end }}
