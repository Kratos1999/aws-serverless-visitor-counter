# AWS Serverless Visitor Counter

![AWS](https://img.shields.io/badge/AWS-API%20Gateway%20%7C%20Lambda%20%7C%20DynamoDB-FF9900?logo=amazonwebservices&logoColor=white)
![IaC](https://img.shields.io/badge/IaC-CloudFormation-blue)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
[![CI/CD](https://github.com/Kratos1999/aws-serverless-visitor-counter/actions/workflows/main.yml/badge.svg?branch=main)](https://github.com/Kratos1999/aws-serverless-visitor-counter/actions/workflows/main.yml)

Contador de visitas **serverless** para el sitio de apuntes de AWS Cloud Practitioner del proyecto
[**aws-serverless-static-website**](https://github.com/Kratos1999/aws-serverless-static-website).
Cada vez que alguien abre el sitio, el navegador llama a una API en **Amazon API Gateway**, una
función de **AWS Lambda** suma uno al contador guardado en **Amazon DynamoDB** y la página muestra
el total de visitas.

La infraestructura está definida como código con **AWS CloudFormation**
([`infra/visitor-counter.yaml`](infra/visitor-counter.yaml)) y se despliega con **GitHub Actions**
mediante **OIDC**, siguiendo el mismo patrón del proyecto del sitio estático.

---

## Objetivos

- Añadir un componente dinámico a un sitio 100 % estático sin administrar servidores.
- Practicar la integración entre API Gateway, Lambda y DynamoDB con permisos de mínimo privilegio.
- Mantener el costo en cero o casi cero dentro de la capa gratuita de AWS.
- Reutilizar el pipeline de CI/CD con OIDC del proyecto anterior.

## Arquitectura

![Diagrama de arquitectura](docs/arquitectura.png)

```mermaid
flowchart LR
    U["Usuario<br/>(navegador)"] -->|"1. Carga la página · HTTP"| SITE[("Bucket S3<br/>sitio estático")]
    U -->|"2. POST /visitas · HTTPS"| API["API Gateway<br/>HTTP API"]
    subgraph AWS["AWS · us-east-2"]
        SITE
        API -->|"3. Invoca"| FN["Lambda<br/>Python 3.13"]
        FN -->|"4. Suma 1 (UpdateItem)"| DB[("DynamoDB<br/>tabla de visitas")]
        FN -.->|logs| CW["CloudWatch Logs"]
        ROLE["Rol IAM<br/>mínimo privilegio"] -.-> FN
        CFN["CloudFormation<br/>stack visitor-counter"] -->|crea y gestiona| API
        DEPLOY["Rol IAM de despliegue<br/>(compartido con el sitio)"]
    end
    DEV["Desarrollador"] -->|git push| GH["GitHub Actions"]
    GH -->|"OIDC · AssumeRoleWithWebIdentity"| DEPLOY
    GH -->|deploy| CFN
```

La fuente del diagrama está en [`docs/arquitectura.mmd`](docs/arquitectura.mmd) y la imagen en
[`docs/arquitectura.png`](docs/arquitectura.png).

### Servicios de AWS y por qué se eligieron

| Servicio | Función | Por qué |
|---|---|---|
| **Amazon API Gateway (HTTP API)** | Expone `POST /visitas` por HTTPS, con CORS limitado al dominio del sitio y límites de peticiones (*throttling*). | Las HTTP API son más baratas y simples que las REST API, y traen CORS integrado. |
| **AWS Lambda** | Ejecuta la lógica: suma uno al contador y devuelve el total en JSON. | Se paga por invocación y no hay servidores que mantener. |
| **Amazon DynamoDB** | Guarda el contador en un único ítem. | `UpdateItem` con `ADD` es atómico: no se pierden visitas aunque lleguen varias a la vez. |
| **AWS IAM** | Rol de ejecución de Lambda con permiso solo para `dynamodb:UpdateItem` sobre la tabla y para escribir en su grupo de logs, y rol de despliegue para GitHub Actions. | Mínimo privilegio y sin access keys de larga duración. |
| **Amazon CloudWatch** | Logs de la función con retención de 7 días y, más adelante, alarmas de errores. | Observabilidad básica sin coste adicional relevante. |
| **AWS CloudFormation** | Define la tabla, la función, la API y los roles en una plantilla. | Infraestructura reproducible y versionada, igual que en el proyecto del sitio. |

## Flujo de una visita

```mermaid
sequenceDiagram
    autonumber
    participant N as Navegador
    participant S3 as Sitio en S3
    participant API as API Gateway
    participant L as Lambda
    participant D as DynamoDB
    N->>S3: GET aws_cloud_practitioner.html
    S3-->>N: HTML + JavaScript
    N->>API: POST /visitas (HTTPS)
    API->>L: Invoca la función
    L->>D: UpdateItem · ADD visitas 1 · ReturnValues=UPDATED_NEW
    D-->>L: visitas = N
    L-->>API: 200 { "visitas": N }
    API-->>N: JSON con cabeceras CORS
    N->>N: Muestra "N visitas" en la página
```

1. El navegador carga el sitio desde el endpoint de sitio web de S3.
2. Un pequeño script de la página hace `POST /visitas` a la URL de API Gateway.
3. API Gateway valida el origen (CORS), aplica los límites de peticiones e invoca la Lambda.
4. La Lambda incrementa el contador de forma atómica en DynamoDB y recibe el valor nuevo.
5. La respuesta vuelve al navegador, que muestra el total.

### Contrato de la API

| Método | Ruta | Respuesta | Uso |
|---|---|---|---|
| `POST` | `/visitas` | `200 {"visitas": 1234}` | Suma una visita y devuelve el total. |

Se usa `POST` y no `GET` porque la llamada cambia datos; así los navegadores y cachés no la
repiten por su cuenta.

### Modelo de datos (DynamoDB)

| Atributo | Tipo | Ejemplo | Descripción |
|---|---|---|---|
| `id` (clave de partición) | String | `aprendeaws-website` | Identifica el sitio; permite contar varios sitios con la misma tabla. |
| `visitas` | Number | `1234` | Total acumulado. |

Operación principal de la Lambda:

```python
respuesta = tabla.update_item(
    Key={"id": "aprendeaws-website"},
    UpdateExpression="ADD visitas :uno",
    ExpressionAttributeValues={":uno": 1},
    ReturnValues="UPDATED_NEW",
)
```

## Seguridad

- **CORS restringido**: la API solo acepta llamadas desde el dominio del sitio.
- **Throttling**: límites de peticiones por segundo en la etapa de la API para evitar abusos y
  costos inesperados. CORS no es autenticación, por eso el límite es la protección real.
- **Mínimo privilegio**: la Lambda solo puede ejecutar `dynamodb:UpdateItem` sobre su tabla; el
  rol de despliegue solo opera sobre el stack y los recursos del proyecto.
- **Sin access keys**: GitHub Actions obtiene credenciales temporales con OIDC, limitado a la rama
  `main` de este repositorio y del repositorio del sitio ([`iam/trust-policy.json`](iam/trust-policy.json)).
- **Rol compartido**: el despliegue reutiliza el rol `github-aprendeaws-deploy` del proyecto del
  sitio. Es más simple de mantener, pero desde cualquiera de los dos repositorios se pueden tocar
  los recursos de ambos proyectos. Un rol por repositorio aislaría mejor cada proyecto.
- **Rol de despliegue acotado**: solo opera sobre el stack `*-aprendeaws-visitor-counter`, la tabla
  `*-aprendeaws-visitas`, la función, su grupo de logs y su rol de ejecución, y solo puede pasar ese
  rol al servicio Lambda. API Gateway no permite limitar por nombre, así que su permiso abarca las
  HTTP API de la región. Como el rol puede crear un rol de IAM, la confianza OIDC limitada a `main`
  es lo que impide que otro lo use.
- **Sin datos personales**: no se guarda IP, cookies ni información del visitante, solo el total.

## Estructura del repositorio

```
.
├── infra/
│   └── visitor-counter.yaml      # Plantilla de CloudFormation (DynamoDB, Lambda y su código, API, IAM, logs)
├── tests/
│   ├── test_lambda_function.py   # Pruebas de la Lambda (pytest + moto)
│   └── requirements.txt          # Dependencias de las pruebas
├── iam/
│   ├── trust-policy.json         # Trust policy del rol compartido (OIDC, ambos repos)
│   ├── permissions-policy.json   # Permisos del contador (como política aparte)
│   └── shared-role-permissions-policy.json  # Política completa del rol compartido (sitio + contador)
├── docs/
│   ├── arquitectura.mmd          # Fuente del diagrama
│   └── arquitectura.png          # Diagrama de arquitectura
├── .github/workflows/main.yml    # Pipeline de CI/CD
└── README.md
```

El código de la Lambda va en línea dentro de la plantilla (`Code.ZipFile`), porque ocupa menos de
4 KB. Así no hace falta un bucket para subir un `.zip` y la plantilla se despliega sola. Las pruebas
extraen ese código de la plantilla y lo ejecutan contra un DynamoDB simulado con `moto`.

## Infraestructura (CloudFormation)

| Recurso | Nombre | Detalle |
|---|---|---|
| Tabla de DynamoDB | `<ENVIRONMENT_ID>-aprendeaws-visitas` | Clave `id` (String), capacidad aprovisionada 1/1. `DeletionPolicy: Retain` para no perder el total si se borra el stack. |
| Grupo de logs | `/aws/lambda/<ENVIRONMENT_ID>-aprendeaws-visitor-counter` | Retención de 7 días. |
| Rol de ejecución | `<ENVIRONMENT_ID>-aprendeaws-visitor-counter-lambda-role` | Solo `dynamodb:UpdateItem` en la tabla y escritura en su grupo de logs. |
| Función Lambda | `<ENVIRONMENT_ID>-aprendeaws-visitor-counter` | Python 3.13, arm64, 128 MB, 3 s. Variables `TABLE_NAME` y `COUNTER_ID`. |
| HTTP API | `<ENVIRONMENT_ID>-aprendeaws-visitor-counter-api` | Ruta `POST /visitas`, etapa `$default` con auto-deploy, CORS para el origen del sitio y *throttling* de 5 peticiones/s con ráfaga de 10. |
| Permiso de invocación | — | Solo la ruta `POST /visitas` de esta API puede invocar la función. |

Parámetros principales: `EnvironmentId` y `AllowedOrigin` (los pasa el pipeline). Los límites de
peticiones, la retención de logs y el `id` del contador tienen valores por defecto.

Salidas del stack: `ApiUrl`, `VisitasUrl` (el endpoint completo para el sitio), `TableName` y
`FunctionName`.

## Pipeline de CI/CD

Definido en [`.github/workflows/main.yml`](.github/workflows/main.yml).

| Job | Cuándo se ejecuta | Qué hace |
|---|---|---|
| **Validar plantilla y Lambda** | Pull requests y pushes a `main` | `cfn-lint` sobre la plantilla y `pytest` sobre el código de la Lambda. |
| **Desplegar en AWS** | Pushes a `main` y ejecución manual | Despliega el stack y publica la URL de la API en el resumen de la ejecución. |

Pasos del despliegue:

1. Obtiene credenciales temporales asumiendo el rol de IAM por **OIDC**.
2. Calcula los nombres a partir de `ENVIRONMENT_ID` y el origen de CORS. Si `ALLOWED_ORIGIN` está
   vacía, usa el endpoint del sitio: `http://<ENVIRONMENT_ID>-aprendeaws-website-<ACCOUNT_ID>.s3-website.<AWS_REGION>.amazonaws.com`.
3. Comprueba si el stack y la tabla ya existen, y se detiene si la tabla existe fuera de
   CloudFormation o si el stack quedó en `ROLLBACK_COMPLETE`.
4. Ejecuta `aws cloudformation deploy` con `CAPABILITY_NAMED_IAM`, porque la plantilla crea un rol
   con nombre propio.
5. Hace una prueba de humo con una petición `OPTIONS` (preflight) desde el origen del sitio. API
   Gateway la responde sin invocar la Lambda, así que comprueba la API y CORS sin sumar visitas.
6. Publica `VisitasUrl` en el resumen de la ejecución.

## Despliegue en una cuenta propia

**Requisitos en AWS**

1. Proveedor de identidad OIDC en IAM: URL `https://token.actions.githubusercontent.com`, audiencia
   `sts.amazonaws.com` (el mismo del proyecto del sitio; solo se crea una vez por cuenta).
2. El rol de despliegue del sitio, `github-aprendeaws-deploy`, con dos cambios:
   - **Confianza:** en *IAM → Roles → github-aprendeaws-deploy → Trust relationships → Edit trust
     policy*, la condición `sub` pasa a ser una lista con la rama `main` de ambos repositorios, como
     en [`iam/trust-policy.json`](iam/trust-policy.json). Varios valores en la misma clave de
     `StringEquals` se evalúan como "cualquiera de ellos". El claim `sub` sigue el formato
     `repo:<owner>@<owner_id>/<repo>@<repo_id>:ref:refs/heads/main`.
   - **Permisos:** reemplazar la política del rol por
     [`iam/shared-role-permissions-policy.json`](iam/shared-role-permissions-policy.json), que une
     los permisos del sitio y los del contador, sustituyendo `<ACCOUNT_ID>` y `<REGION>`. Ocupa unos
     4.100 caracteres sin espacios, dentro del límite de IAM. Como alternativa, se puede dejar la
     política del sitio como está y añadir una segunda política con solo los permisos del contador,
     [`iam/permissions-policy.json`](iam/permissions-policy.json).

**Variables del repositorio** (*Settings → Secrets and variables → Actions → Variables*)

| Variable | Descripción | Valor por defecto |
|---|---|---|
| `AWS_ROLE_ARN` | ARN del rol de despliegue, `arn:aws:iam::<ACCOUNT_ID>:role/github-aprendeaws-deploy` | Obligatoria |
| `ENVIRONMENT_ID` | Identificador del entorno; forma parte del nombre del stack y de los recursos | `dev` |
| `AWS_REGION` | Región de despliegue (la misma del sitio) | `us-east-1` |
| `ALLOWED_ORIGIN` | Origen que puede leer la API (CORS), sin barra final | Endpoint S3 del sitio con el mismo `ENVIRONMENT_ID` |

No hace falta ningún secreto: OIDC reemplaza las access keys.

Con esto configurado, cada push a `main` despliega el contador. También puede lanzarse manualmente
desde la pestaña *Actions* con **Run workflow**.

**Integración con el sitio**

1. Copiar `VisitasUrl` del resumen de la ejecución (o de las salidas del stack en CloudFormation).
2. En `aws_cloud_practitioner.html` del repo del sitio, poner esa URL en `const API_URL` y hacer push.
3. Si el sitio cambia de dominio (por ejemplo, CloudFront con HTTPS), actualizar `ALLOWED_ORIGIN`
   y volver a ejecutar el pipeline.

## Costos

Con el tráfico de un sitio de portafolio, el costo esperado es de cero o unos centavos al mes.

| Servicio | Capa gratuita | Nota |
|---|---|---|
| **Lambda** | 1 millón de invocaciones y 400.000 GB-s al mes, siempre gratis. | Cada visita es una invocación corta. |
| **DynamoDB** | 25 GB, 25 RCU y 25 WCU aprovisionadas, siempre gratis. | La tabla usa capacidad aprovisionada de 1 RCU y 1 WCU, dentro de la capa gratuita. |
| **API Gateway (HTTP API)** | Depende del tipo de cuenta y de su antigüedad. | Fuera de la capa gratuita, alrededor de 1 USD por millón de peticiones. |
| **CloudWatch Logs** | 5 GB de ingesta al mes. | El grupo de logs guarda solo 7 días. |

Desde julio de 2025 las cuentas nuevas de AWS reciben créditos en lugar de la capa gratuita de
12 meses, así que conviene confirmar los valores en la
[calculadora de precios de AWS](https://calculator.aws/) y crear un presupuesto en **AWS Budgets**
antes de desplegar.

## Próximos pasos

- [x] Plantilla de CloudFormation con DynamoDB, Lambda, HTTP API y roles de IAM.
- [x] Función Lambda en Python con pruebas unitarias (`pytest` + `moto`).
- [x] Pipeline de GitHub Actions con OIDC: `cfn-lint`, pruebas y despliegue.
- [x] Script del contador en el sitio estático (contando una visita por sesión con `sessionStorage`).
- [ ] Poner la URL de la API desplegada en el sitio.
- [ ] Alarmas de CloudWatch (errores de Lambda, peticiones 5xx) y presupuesto en AWS Budgets.
- [ ] Al mover el sitio a CloudFront con HTTPS y dominio propio, actualizar `ALLOWED_ORIGIN`.
- [ ] Límite de permisos (*permissions boundary*) para el rol que crea el pipeline.
- [ ] Separar el rol de despliegue en uno por repositorio.

## Proyectos relacionados

- [aws-serverless-static-website](https://github.com/Kratos1999/aws-serverless-static-website):
  sitio estático en S3 con CloudFormation y GitHub Actions, donde se mostrará este contador.

## Tecnologías

Amazon API Gateway · AWS Lambda · Amazon DynamoDB · AWS IAM (OIDC) · Amazon CloudWatch ·
AWS CloudFormation · GitHub Actions · Python · JavaScript
