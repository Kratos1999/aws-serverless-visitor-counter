# AWS Serverless Visitor Counter

![AWS](https://img.shields.io/badge/AWS-API%20Gateway%20%7C%20Lambda%20%7C%20DynamoDB-FF9900?logo=amazonwebservices&logoColor=white)
![IaC](https://img.shields.io/badge/IaC-CloudFormation-blue)
![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![Estado](https://img.shields.io/badge/estado-en%20dise%C3%B1o-lightgrey)

Contador de visitas **serverless** para el sitio de apuntes de AWS Cloud Practitioner del proyecto
[**aws-serverless-static-website**](https://github.com/Kratos1999/aws-serverless-static-website).
Cada vez que alguien abre el sitio, el navegador llama a una API en **Amazon API Gateway**, una
función de **AWS Lambda** suma uno al contador guardado en **Amazon DynamoDB** y la página muestra
el total de visitas.

La infraestructura se definirá como código con **AWS CloudFormation** y se desplegará con
**GitHub Actions** mediante **OIDC**, siguiendo el mismo patrón del proyecto del sitio estático.

> **Estado:** este repositorio documenta el diseño. El código y la infraestructura se construyen
> por fases; ver [Próximos pasos](#próximos-pasos).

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
        DEPLOY["Rol IAM de despliegue"]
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
| **AWS IAM** | Rol de ejecución de Lambda con permiso solo para `dynamodb:UpdateItem` sobre la tabla, y rol de despliegue para GitHub Actions. | Mínimo privilegio y sin access keys de larga duración. |
| **Amazon CloudWatch** | Logs de la función y, más adelante, alarmas de errores. | Observabilidad básica sin coste adicional relevante. |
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
  `main` de este repositorio.
- **Sin datos personales**: no se guarda IP, cookies ni información del visitante, solo el total.

## Estructura del repositorio (planificada)

```
.
├── backend/
│   └── lambda_function.py        # Lógica del contador
├── tests/
│   └── test_lambda_function.py   # Pruebas unitarias (pytest + moto)
├── infra/
│   └── visitor-counter.yaml      # Plantilla de CloudFormation (DynamoDB, Lambda, API, IAM)
├── iam/
│   ├── trust-policy.json         # Trust policy del rol de despliegue (OIDC)
│   └── permissions-policy.json   # Permisos de mínimo privilegio
├── frontend/
│   └── contador.js               # Script que se integra en el sitio
├── docs/
│   ├── arquitectura.mmd          # Fuente del diagrama
│   └── arquitectura.png          # Diagrama de arquitectura
├── .github/workflows/main.yml    # Pipeline de CI/CD
└── README.md
```

## Despliegue (planificado)

**Requisitos**

1. Cuenta de AWS con el proveedor OIDC de GitHub ya configurado (el mismo del proyecto del sitio).
2. Rol de IAM de despliegue con los permisos de [`iam/permissions-policy.json`](iam/permissions-policy.json).
3. Variables del repositorio: `AWS_ROLE_ARN`, `ENVIRONMENT_ID` y `AWS_REGION` (`us-east-2`, la
   región del sitio).

**Pipeline**

| Job | Cuándo se ejecuta | Qué hará |
|---|---|---|
| **Validar** | Pull requests y pushes a `main` | `cfn-lint` sobre la plantilla y `pytest` sobre la Lambda. |
| **Desplegar** | Pushes a `main` y ejecución manual | Empaqueta la Lambda, ejecuta `aws cloudformation deploy` y publica la URL de la API en el resumen. |

**Integración con el sitio**

1. Copiar la URL de la API que muestra el pipeline.
2. Añadir el script de `frontend/contador.js` al sitio y configurar esa URL.
3. Añadir el dominio del sitio a los orígenes permitidos de CORS en la plantilla.

Nombres previstos: stack `<ENVIRONMENT_ID>-aprendeaws-visitor-counter` y tabla
`<ENVIRONMENT_ID>-aprendeaws-visitas`.

## Costos

Con el tráfico de un sitio de portafolio, el costo esperado es de cero o unos centavos al mes.

| Servicio | Capa gratuita | Nota |
|---|---|---|
| **Lambda** | 1 millón de invocaciones y 400.000 GB-s al mes, siempre gratis. | Cada visita es una invocación corta. |
| **DynamoDB** | 25 GB de almacenamiento siempre gratis. | En modo *on-demand* se paga por escritura, fracciones de centavo con este volumen. Alternativa: capacidad aprovisionada de 1 RCU y 1 WCU, dentro de la capa gratuita. |
| **API Gateway (HTTP API)** | Depende del tipo de cuenta y de su antigüedad. | Fuera de la capa gratuita, alrededor de 1 USD por millón de peticiones. |
| **CloudWatch Logs** | 5 GB de ingesta al mes. | Se configurará una retención corta de logs. |

Desde julio de 2025 las cuentas nuevas de AWS reciben créditos en lugar de la capa gratuita de
12 meses, así que conviene confirmar los valores en la
[calculadora de precios de AWS](https://calculator.aws/) y crear un presupuesto en **AWS Budgets**
antes de desplegar.

## Próximos pasos

- [ ] Plantilla de CloudFormation con DynamoDB, Lambda, HTTP API y roles de IAM.
- [ ] Función Lambda en Python con pruebas unitarias (`pytest` + `moto`).
- [ ] Pipeline de GitHub Actions con OIDC: `cfn-lint`, pruebas y despliegue.
- [ ] Script del contador e integración en el sitio estático.
- [ ] Alarmas de CloudWatch (errores de Lambda, peticiones 5xx) y presupuesto en AWS Budgets.
- [ ] Contar una visita por sesión del navegador (`sessionStorage`) para no inflar el total al recargar.
- [ ] Al mover el sitio a CloudFront con HTTPS y dominio propio, actualizar los orígenes de CORS.

## Proyectos relacionados

- [aws-serverless-static-website](https://github.com/Kratos1999/aws-serverless-static-website):
  sitio estático en S3 con CloudFormation y GitHub Actions, donde se mostrará este contador.

## Tecnologías

Amazon API Gateway · AWS Lambda · Amazon DynamoDB · AWS IAM (OIDC) · Amazon CloudWatch ·
AWS CloudFormation · GitHub Actions · Python · JavaScript
