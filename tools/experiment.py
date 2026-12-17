"""governance の ID で、権限の境界を実環境で確かめる（使い捨て。main には入れない）。第 3 回。"""

from __future__ import annotations

import json
import sys
import time
import uuid
from pathlib import Path

from alzkit import config
from alzkit.arm import ArmError, ArmOperationFailed, ArmWriter
from alzkit.credential import default_credential

MG_API = "2023-04-01"
RA_API = "2022-04-01"
PA_API = "2024-04-01"
MG = "/providers/Microsoft.Management/managementGroups"
OWNER = "8e3af657-a8ff-443c-a75c-2fe8c4bcb635"
GOVERNANCE = "9e078c28-f612-423a-b672-2eb381429875"

platform = config.load(Path("config"), Path("schemas"))
arm = ArmWriter(default_credential(platform.tenant_id), poll_timeout=600)
canary = f"{platform.root_id}-canary"
x1 = f"{canary}-x1"
results: dict[str, str] = {}
start = time.time()


def step(name: str, action) -> object:
    try:
        value = action()
        results[name] = "OK"
        print(f"[OK]   +{time.time() - start:5.0f}s {name}", flush=True)
        return value
    except (ArmError, ArmOperationFailed, TimeoutError) as error:
        message = str(error).split("&c=")[0][-400:] if "&c=" in str(error) else str(error)[-500:]
        results[name] = f"FAIL {message}"
        print(f"[FAIL] +{time.time() - start:5.0f}s {name}: {str(error)[:120]} ... {str(error)[-300:]}", flush=True)
        return None


def mg_body(display: str) -> dict:
    return {"properties": {"displayName": display, "details": {"parent": {"id": f"{MG}/{canary}"}}}}


def at_scope(scope: str) -> list[dict]:
    return list(arm.list(f"{scope}/providers/Microsoft.Authorization/roleAssignments", RA_API, **{"$filter": "atScope()"}))


def drop_creator_owner() -> int:
    dropped = 0
    for row in at_scope(f"{MG}/{x1}"):
        p = row["properties"]
        if p["principalId"] == GOVERNANCE and p["scope"].lower().endswith(x1) and p["roleDefinitionId"].endswith(OWNER):
            arm.delete(row["id"], RA_API)
            dropped += 1
    return dropped


if len(sys.argv) > 1 and sys.argv[1] == "cleanup":
    step("cleanup: delete x1", lambda: arm.delete(f"{MG}/{x1}", MG_API))
    sys.exit(0)

step("A1 create x1", lambda: arm.put(f"{MG}/{x1}", MG_API, mg_body("experiment")))
print("dropped:", step("A2 drop creator Owner", drop_creator_owner))
time.sleep(60)
print("own direct assignments on x1:", [r["properties"]["roleDefinitionId"].split("/")[-1] for r in at_scope(f"{MG}/{x1}") if r["properties"]["principalId"] == GOVERNANCE and r["properties"]["scope"].lower().endswith(x1)])

assignment_id = f"{MG}/{x1}/providers/Microsoft.Authorization/policyAssignments/exp-identity"
assignment = step(
    "B1 create policy assignment with identity",
    lambda: arm.put(
        assignment_id,
        PA_API,
        {
            "location": "japaneast",
            "identity": {"type": "SystemAssigned"},
            "properties": {
                "displayName": "experiment",
                "policyDefinitionId": "/providers/Microsoft.Authorization/policyDefinitions/06a78e20-9358-41c9-923c-fb736d382a4d",
                "enforcementMode": "DoNotEnforce",
            },
        },
    ),
)
created: list[str] = []
if assignment:
    principal = assignment["identity"]["principalId"]

    def assign(role: str, principal_id: str, principal_type: str | None = "ServicePrincipal") -> str:
        path = f"{MG}/{x1}/providers/Microsoft.Authorization/roleAssignments/{uuid.uuid4()}"
        properties = {"roleDefinitionId": f"/providers/Microsoft.Authorization/roleDefinitions/{role}", "principalId": principal_id}
        if principal_type:
            properties["principalType"] = principal_type
        last = None
        for _ in range(8):
            try:
                arm.put(path, RA_API, {"properties": properties})
                created.append(path)
                return path
            except ArmError as error:
                last = error
                if error.code != "PrincipalNotFound":
                    raise
                time.sleep(10)
        raise last

    step("B2 allowed role (Log Analytics Contributor) to policy identity -> expect OK", lambda: assign("92aaf0da-9dab-42b6-94a3-d43ce8d16293", principal))
    step("B3 role outside allow-list (Key Vault Administrator) to policy identity -> expect FAIL", lambda: assign("00482a5a-887f-4fb3-b363-3b7fe8e74483", principal))
    step("B4 allowed role to a CI identity (governance itself) -> expect FAIL", lambda: assign("92aaf0da-9dab-42b6-94a3-d43ce8d16293", GOVERNANCE))
    step("B5 Owner to governance itself -> expect FAIL", lambda: assign(OWNER, GOVERNANCE))
    step("B6 allowed role without principalType -> ?", lambda: assign("b24988ac-6180-42a0-ab88-20f7382dd24c", principal, None))
    step("B7 Owner (in allow-list) to policy identity -> expect OK", lambda: assign(OWNER, principal))
    for path in list(created):
        step(f"B8 delete role assignment {path[-36:]} -> expect OK", lambda path=path: arm.delete(path, RA_API))
    step("B9 delete policy assignment", lambda: arm.delete(assignment_id, PA_API))

step("C1 delete x1", lambda: arm.delete(f"{MG}/{x1}", MG_API))
deleted_at = time.time()
for attempt in range(1, 31):
    done = step(f"C2 recreate x1 (attempt {attempt}, {time.time() - deleted_at:.0f}s after delete)", lambda: arm.put(f"{MG}/{x1}", MG_API, mg_body("experiment again")))
    if done:
        break
    state = arm.get_or_none(f"{MG}/{x1}", MG_API)
    print("   exists after failure:", state is not None, flush=True)
    time.sleep(30)
print("dropped:", step("C3 drop creator Owner", drop_creator_owner))
step("C4 delete x1", lambda: arm.delete(f"{MG}/{x1}", MG_API))
print(json.dumps(results, indent=2, ensure_ascii=False))
