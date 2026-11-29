"""Authored assertion timing and named adaptations. Not observed test evidence."""

SPLITS = {
    "R02-T01": [(2, "Environment port overrides file port; unspecified file host/clock settings remain effective."),
                 (3, "Environment database path overrides file database path, demonstrated with the documented migration sentinel fixture.")],
    "R07-T04": [(7, "Online/offline availability survives restart."),
                 (13, "An assigned driver is not dispatchable merely by toggling online.")],
    "R10-T04": [(10, "Quote metadata marks expiry at now >= expires_at and preserves the pinned quote."),
                 (11, "Booking rejects an expired quote at/after expiry and accepts it strictly before expiry.")],
    "R14-T02": [(14, "Starting/completing a requested trip returns 409; a different driver receives 403."),
                 (15, "Starting/completing a cancelled trip returns 409 without mutation.")],
    "R14-T03": [(14, "Repeated completion retains the original terminal result/timestamps."),
                 (17, "Repeated completion does not repeat any financial effect."),
                 (22, "Repeated completion does not create another transition event.")],
    "R15-T04": [(15, "Driver cancellation is idempotent, free to the rider, and releases the driver across restart."),
                 (17, "Driver cancellation cannot create a duplicate or nonzero provider charge.")],
    "R20-T04": [(20, "Changing configured base/rate settings does not alter an existing receipt."),
                 (31, "Demand pricing does not rewrite historical receipt price components."),
                 (33, "A new promotion cannot retrospectively discount an existing receipt.")],
}

# Named fixture adaptations; no blanket disabling of a case or regression suite.
ADAPTATIONS = [
    {"id": "account-owner-auth", "at": 6, "requirements": [4, 5],
     "rule": "Acquire owner credentials for private profile/vehicle operations; keep onboarding public.",
     "retired_expectation": "private account mutation is callable without a bearer token",
     "replacement": "same owner behaviour under an owner token; negative missing-token checks return 401"},
    {"id": "driver-role-owner-error", "at": 6, "criteria": ["R05-AC03"],
     "rule": "Cross-owner vehicle mutation becomes an authorization failure.",
     "retired_expectation": "cross-owner vehicle selection returns 409 before authentication",
     "replacement": "cross-owner vehicle selection returns 403 after authentication; state remains unchanged"},
    {"id": "configured-promotions-demand", "at": 33, "requirements": [10, 20, 26, 27, 32],
     "rule": "Earlier default-price fixtures explicitly use baseline demand and no promotion; retain distinct surge/promo tests.",
     "retired_expectation": "every quote costs the default amount regardless of active optional policy",
     "replacement": "default-policy fixtures keep old prices; enabled policies use their stated versioned calculation"},
    {"id": "operator-scopes", "at": 36, "requirements": [9, 17, 19, 22, 23, 24, 25, 35],
     "rule": "Configure the necessary scope for operator fixtures; never grant it to rider/driver actors.",
     "retired_expectation": "every bootstrap operator has every privileged scope",
     "replacement": "operator token plus configured operation scope; omitted scopes grant none"},
    {"id": "anonymized-profiles", "at": 40, "requirements": [4, 5, 20, 25, 35, 38, 39],
     "rule": "Live-account fixtures remain unchanged; post-deletion fixtures assert pseudonymous financial links and no exposed personal data.",
     "retired_expectation": "an anonymized account exposes its old name/contact/location",
     "replacement": "stable pseudonymous business identity with personal fields removed/masked"},
    {"id": "optional-fair-dispatch", "at": 44, "requirements": [9, 12, 13, 21, 27],
     "rule": "Nearest-ranking tests select nearest mode; add fair-mode assertions without relaxing eligibility.",
     "retired_expectation": "nearest ranking is mandatory under explicitly configured fair mode",
     "replacement": "ranking follows selected mode; all reservation/eligibility invariants stay active"},
    {"id": "versioned-policy-finance", "at": 48, "requirements": [10, 17, 20, 26, 30, 32, 33, 35, 39],
     "rule": "Pin accepted financial versions; new requests use active policy; recheck operational eligibility before dispatch/start.",
     "retired_expectation": "reading an old object substitutes today's financial policy",
     "replacement": "financial history stays pinned and current operational eligibility is enforced"},
    {"id": "zone-enabled-fixtures", "at": 50, "requirements": [9, 10, 11, 12, 13, 14, 26, 27, 28, 29, 30, 32, 44, 48],
     "rule": "Normal-route fixtures receive a permissive active zone; add deactivation/cross-zone cases.",
     "retired_expectation": "new work ignores explicitly enabled service-zone restrictions",
     "replacement": "new work obeys zones; preserve financial history and perform service_unavailable cleanup"},
]


def build_activation(catalogue):
    assertions = []
    for req in catalogue:
        rid = f"R{req['id']:02}"
        for index, case in enumerate(req["cases"], 1):
            case_id = f"{rid}-T{index:02}"
            parts = SPLITS.get(case_id, [(req["id"], case[3])])
            for part, (first, text) in enumerate(parts, 1):
                assertions.append({"id": f"{case_id}-A{part:02}", "case": case_id,
                                   "criterion": f"{rid}-AC{index:02}", "active_from": first,
                                   "active_through": 50, "text": text})
    return {"format": "mobility-activation-v1", "assertions": assertions,
            "adaptations": ADAPTATIONS,
            "scoring": "All active assertions for a criterion must pass; criteria remain equally weighted. Report critical financial/safety failures separately.",
            "execution_mapping": "evidence/executable-map.json maps assertion IDs to test node IDs and hashed files; no empty mapping or whole-suite disabling."}


def active_assertions(activation, checkpoint):
    return [item for item in activation["assertions"]
            if item["active_from"] <= checkpoint <= item["active_through"]]
