"""Tests for GET /v1/user-points-history/{userId}."""

import json
from unittest.mock import patch

import boto3
from moto import mock_aws

_APP = "functions.user_points_history.app"
_TABLE = "test_history"


def _create_history_table(client):
    with open("local_schema/user_points_history_dev_table.json") as schema_file:
        schema = json.load(schema_file)
    schema["TableName"] = _TABLE
    client.create_table(**schema)


def _put_award(client, user_id, award_id, occurred_at):
    client.put_item(
        TableName=_TABLE,
        Item={
            "userId": {"S": user_id},
            "awardId": {"S": award_id},
            "occurredAt": {"N": str(occurred_at)},
            "points": {"N": "10"},
        },
    )


def _get(user_id, **query):
    from functions.user_points_history.app import handler

    result = handler(
        {"pathParameters": {"userId": user_id}, "queryStringParameters": query}, None
    )
    return result["statusCode"], json.loads(result["body"])


@mock_aws
def test_pages_through_only_that_users_history_newest_first():
    client = boto3.client("dynamodb", region_name="us-east-1")
    _create_history_table(client)
    # awardId order deliberately differs from time order
    _put_award(client, "user9", "a", 200)
    _put_award(client, "user9", "b", 300)
    _put_award(client, "user9", "c", 100)
    _put_award(client, "other", "d", 400)

    with patch(f"{_APP}.dynamodb_client", client), patch(f"{_APP}.history_table_name", _TABLE):
        status, first = _get("user9", limit="2")
        assert status == 200
        assert [item["awardId"] for item in first["items"]] == ["b", "a"]
        assert first["items"][0]["points"] == 10

        status, second = _get("user9", limit="2", nextToken=first["nextToken"])
        assert status == 200
        assert [item["awardId"] for item in second["items"]] == ["c"]
        assert second["nextToken"] is None

        status, _ = _get("other", nextToken=first["nextToken"])
        assert status == 400


def test_rejects_bad_limit_and_token():
    from functions.user_points_history.app import encode_key

    for query in (
        {"limit": "0"},
        {"limit": "101"},
        {"limit": "abc"},
        {"nextToken": "not-base64!"},
        {"nextToken": encode_key({"userId": {"S": "user9"}})},
    ):
        status, _ = _get("user9", **query)
        assert status == 400, query
