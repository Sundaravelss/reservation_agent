"""Connect or check the operator's personal Outlook account without sending mail."""
import argparse
from http.client import HTTPException
import re
import sys

from botocore.exceptions import BotoCoreError, ClientError
from requests.exceptions import RequestException

from meetings_agent.outlook_oauth import access, authorize


def show_code(uri, code):
    print(f"On your own device, open {uri} and enter {code}.", file=sys.stderr, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--secret-arn", required=True, help="Precreated Secrets Manager secret in the active AWS region.")
    parser.add_argument("--client-id", required=True, help="Microsoft public-client application ID.")
    parser.add_argument("--expected-mailbox", required=True, help="Owner's primary personal Outlook address.")
    parser.add_argument("--check", action="store_true", help="Verify existing consent and identity without sending mail.")
    args = parser.parse_args()
    if not re.fullmatch(r"arn:[\w-]+:secretsmanager:[\w-]+:\d{12}:secret:[\w/+@.=-]+", args.secret_arn):
        parser.error("Provide the complete Secrets Manager ARN.")
    if not args.check and not (sys.stdin.isatty() and sys.stderr.isatty()):
        parser.error("Run connection setup in your private interactive terminal.")
    try:
        if args.check:
            access(args.secret_arn, expected_client=args.client_id, expected_mailbox=args.expected_mailbox, verify=True)
        else:
            authorize(args.secret_arn, args.client_id, args.expected_mailbox, show_code)
    except ValueError as exc:
        # MSAL and transport exceptions may contain server responses. Keep them out of terminal logs.
        parser.exit(1, f"Connection failed ({type(exc).__name__}). Check the expected mailbox, consent and client ID.\n")
    except (ClientError, BotoCoreError, OSError, HTTPException, RequestException, KeyError) as exc:
        parser.exit(1, f"Connection failed ({type(exc).__name__}). Check the secret, service and permissions.\n")
    print("Personal Outlook connection verified. No email was sent.")


if __name__ == "__main__":
    main()
