"""Lambda handler — GET /v1/user-points-history/{userId}"""

import base64
import binascii
import json
import os
from decimal import Decimal

import boto3
from fridge_info_queries import return_fridge_report_notes


def get_ddb_client():
    """Create a DynamoDB client for AWS or local development."""
    deployment_target = os.getenv("DEPLOYMENT_TARGET", "local")

    if deployment_target == "aws":
        return boto3.client("dynamodb")

    return boto3.client(
        "dynamodb",
        endpoint_url="http://localstack:4566",
    )


dynamodb_client = get_ddb_client()
history_table_name = os.environ["USER_POINTS_HISTORY_TABLE"]


def handler(event, context):
    user_id = (event.get("pathParameters") or {}).get("userId")
    if not user_id:
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({"error": "userId path parameter is required"}),
        }

    params = event.get("queryStringParameters") or {}

    try:
        limit = int(params.get("limit", "20"))

        if not 1 <= limit <= 100:
            raise ValueError("Invalid limit")

        start_key = decode_key(params.get("nextToken"), user_id)

    except (ValueError, TypeError, binascii.Error):
        return {
            "statusCode": 400,
            "headers": {"Content-Type": "application/json"},
            "body": json.dumps({
                "error": "Provide a limit from 1 to 100 and a valid nextToken"
            }),
        }

    page = return_fridge_report_notes(
        dynamodb_client,
        history_table_name,
        user_id,
        limit=limit,
        last_evaluated_key=start_key,
    )

    return {
        "statusCode": 200,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps({
            "items": page["items"],
            "nextToken": encode_key(page["lastEvaluatedKey"]),
        }, default=_json_default),
    }


def _json_default(value):
    # DynamoDB numbers deserialize as Decimal
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return str(value)


def encode_key(key: dict | None) -> str | None:
    if not key:
        return None

    raw = json.dumps(key).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def decode_key(token: str | None, user_id: str) -> dict | None:
    if not token:
        return None

    raw = base64.b64decode(
        token,
        altchars=b"-_",
        validate=True,
    )
    key = json.loads(raw.decode("utf-8"))

    # DynamoDB rejects a malformed start key, so check its shape up front
    key_types = {"userId": "S", "awardId": "S", "occurredAt": "N"}
    if not isinstance(key, dict) or key.keys() != key_types.keys():
        raise ValueError("Invalid pagination token")

    for name, value_type in key_types.items():
        value = key[name]
        if (
            not isinstance(value, dict)
            or value.keys() != {value_type}
            or not isinstance(value[value_type], str)
        ):
            raise ValueError("Invalid pagination token")

    int(key["occurredAt"]["N"])

    if key["userId"]["S"] != user_id:
        raise ValueError("Pagination token belongs to another user")

    return key