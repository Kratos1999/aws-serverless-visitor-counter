"""Pruebas del codigo de la Lambda, que vive en linea en infra/visitor-counter.yaml.

La prueba lee la plantilla, extrae Code.ZipFile de CounterFunction y lo carga como
modulo. DynamoDB se simula con moto, asi que no se usa ninguna cuenta de AWS.
"""

import importlib.util
import json
import sys
from pathlib import Path

import boto3
import pytest
import yaml
from moto import mock_aws

PLANTILLA = Path(__file__).resolve().parents[1] / "infra" / "visitor-counter.yaml"
TABLA = "test-aprendeaws-visitas"
REGION = "us-east-2"


class _CargadorCfn(yaml.SafeLoader):
    """Lee YAML de CloudFormation ignorando las etiquetas !Ref, !Sub, !GetAtt..."""


def _ignorar_etiqueta(loader, _sufijo, nodo):
    if isinstance(nodo, yaml.ScalarNode):
        return loader.construct_scalar(nodo)
    if isinstance(nodo, yaml.SequenceNode):
        return loader.construct_sequence(nodo)
    return loader.construct_mapping(nodo)


_CargadorCfn.add_multi_constructor("!", _ignorar_etiqueta)


def _codigo_lambda():
    plantilla = yaml.load(PLANTILLA.read_text(encoding="utf-8"), Loader=_CargadorCfn)
    return plantilla["Resources"]["CounterFunction"]["Properties"]["Code"]["ZipFile"]


def _cargar_modulo(tmp_path):
    archivo = tmp_path / "index.py"
    archivo.write_text(_codigo_lambda(), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("index", archivo)
    modulo = importlib.util.module_from_spec(spec)
    sys.modules.pop("index", None)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def entorno(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("TABLE_NAME", TABLA)
    monkeypatch.setenv("COUNTER_ID", "aprendeaws-website")


def _crear_tabla():
    boto3.client("dynamodb", region_name=REGION).create_table(
        TableName=TABLA,
        AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
        KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
        BillingMode="PROVISIONED",
        ProvisionedThroughput={"ReadCapacityUnits": 1, "WriteCapacityUnits": 1},
    )


@mock_aws
def test_cada_llamada_suma_una_visita(entorno, tmp_path):
    _crear_tabla()
    lambda_function = _cargar_modulo(tmp_path)

    primera = lambda_function.lambda_handler({}, None)
    segunda = lambda_function.lambda_handler({}, None)

    assert primera["statusCode"] == 200
    assert json.loads(primera["body"]) == {"visitas": 1}
    assert json.loads(segunda["body"]) == {"visitas": 2}
    assert primera["headers"]["Content-Type"] == "application/json"


@mock_aws
def test_guarda_el_total_en_dynamodb(entorno, tmp_path):
    _crear_tabla()
    lambda_function = _cargar_modulo(tmp_path)

    for _ in range(3):
        lambda_function.lambda_handler({}, None)

    item = boto3.resource("dynamodb", region_name=REGION).Table(TABLA).get_item(
        Key={"id": "aprendeaws-website"}
    )["Item"]
    assert int(item["visitas"]) == 3


@mock_aws
def test_responde_500_si_dynamodb_falla(entorno, tmp_path):
    # Sin crear la tabla: UpdateItem falla con ResourceNotFoundException
    lambda_function = _cargar_modulo(tmp_path)

    resultado = lambda_function.lambda_handler({}, None)

    assert resultado["statusCode"] == 500
    assert json.loads(resultado["body"]) == {"error": "No se pudo actualizar el contador"}
