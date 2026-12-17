"""governance の ID で、権限の境界を実環境で確かめる（使い捨て。main には入れない）。"""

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

platform = config.load(Path("config"), Path("schemas"))
arm = ArmWriter(default_credential(platform.tenant_id), poll_timeout=600)
canary = f"{platform.root_id}-canary"
x1, x2 = f"{canary}-x1", f"{canary}-x2"
identity_sub = platform.subscriptions["identity"]
security_sub = platform.subscriptions["security"]
results: dict[str, str] = {}


def step(name: str, action) -> object:
    try:
        value = action()
        results[name] = "OK"
        print(f"[OK]   {name}", flush=True)
        return value
    except (ArmError, ArmOperationFailed, TimeoutError) as error:
        results[name] = f"FAIL {error}"
        print(f"[FAIL] {name}: {error}", flush=True)
        return None


def mg_body(display: str, parent: str) -> dict:
    return {"properties": {"displayName": display, "details": {"parent": {"id": f"{MG}/{parent}"}}}}


def parent_of(subscription_id: str) -> str:
    for anchor in (platform.root_id, canary):
        try:
            for item in arm.list(f"{MG}/{anchor}/descendants", MG_API):
                if item["name"] == subscription_id:
                    return item["properties"]["parent"]["id"].split("/")[-1]
        except ArmError as error:
            print(f"   descendants of {anchor}: {error.status_code} {error.code}")
    return "(outside the anchors)"


def show_assignments(scope: str) -> None:
    rows = list(arm.list(f"{scope}/providers/Microsoft.Authorization/roleAssignments", RA_API, **{"$filter": "atScope()"}))
    for row in rows:
        p = row["properties"]
        print("   ", p["scope"], p["roleDefinitionId"].split("/")[-1], p["principalId"], p.get("principalType"), "cond" if p.get("condition") else "", flush=True)


me = None
mode = sys.argv[1] if len(sys.argv) > 1 else "run"

if mode == "cleanup":
    step("cleanup: unlink identity", lambda: arm.delete(f"{MG}/{x1}/subscriptions/{identity_sub}", MG_API))
    step("cleanup: unlink security", lambda: arm.delete(f"{MG}/{x1}/subscriptions/{security_sub}", MG_API))
    step("cleanup: delete x2", lambda: arm.delete(f"{MG}/{x2}", MG_API))
    step("cleanup: delete x1", lambda: arm.delete(f"{MG}/{x1}", MG_API))
    sys.exit(0)

# E1: 子の管理グループを作れるか（requireAuthorizationForGroupCreation = true の下で）
step("E1 create child MG under canary anchor", lambda: arm.put(f"{MG}/{x1}", MG_API, mg_body("experiment 1", canary)))
# E2: 作成者に Owner が付くか
print("E2 role assignments at x1 (atScope, includes inherited):")
step("E2 list role assignments", lambda: show_assignments(f"{MG}/{x1}"))
# E7: 孫を作れるか
step("E7 create grandchild MG", lambda: arm.put(f"{MG}/{x2}", MG_API, mg_body("experiment 2", x1)))

# E3: alz の直下にあるサブスクリプションを動かせるか（権限は alz から継承）
print("identity sub parent before:", parent_of(identity_sub))
step("E3 move sub from alz (inherited rights)", lambda: arm.put(f"{MG}/{x1}/subscriptions/{identity_sub}", MG_API, {}))
print("identity sub parent after:", parent_of(identity_sub))
# E4: テナントルートの直下にあるサブスクリプションを動かせるか（サブスクリプションに条件つき RBAC 管理者だけ）
print("security sub parent before:", parent_of(security_sub))
step("E4 move sub from tenant root (sub-scope conditional RBAC admin)", lambda: arm.put(f"{MG}/{x1}/subscriptions/{security_sub}", MG_API, {}))
print("security sub parent after:", parent_of(security_sub))

# E8: ポリシーの ID へのロール割り当て（条件の確認）
assignment_id = f"{MG}/{x1}/providers/Microsoft.Authorization/policyAssignments/exp-identity"
assignment = step(
    "E8a create policy assignment with identity",
    lambda: arm.put(
        assignment_id,
        PA_API,
        {
            "location": "japaneast",
            "identity": {"type": "SystemAssigned"},
            "properties": {
                "displayName": "experiment",
                # Audit VMs that do not use managed disks
                "policyDefinitionId": "/providers/Microsoft.Authorization/policyDefinitions/06a78e20-9358-41c9-923c-fb736d382a4d",
                "enforcementMode": "DoNotEnforce",
            },
        },
    ),
)
if assignment:
    principal = assignment["identity"]["principalId"]
    governance = json.loads(json.dumps(arm.get(f"/subscriptions/{platform.control_plane_subscription_id}/resourceGroups/rg-{platform.root_id}-control-jpe/providers/Microsoft.ManagedIdentity/userAssignedIdentities/id-{platform.root_id}-cicd-governance", "2023-01-31")))["properties"]["principalId"]

    def assign(role: str, principal_id: str, scope: str = f"{MG}/{x1}"):
        name = str(uuid.uuid4())
        path = f"{scope}/providers/Microsoft.Authorization/roleAssignments/{name}"
        last = None
        for _ in range(6):
            try:
                arm.put(path, RA_API, {"properties": {"roleDefinitionId": f"/providers/Microsoft.Authorization/roleDefinitions/{role}", "principalId": principal_id, "principalType": "ServicePrincipal"}})
                return path
            except ArmError as error:
                last = error
                if error.code != "PrincipalNotFound":
                    raise
                time.sleep(10)
        raise last

    allowed = step("E8b allowed role (Log Analytics Contributor) to policy identity", lambda: assign("92aaf0da-9dab-42b6-94a3-d43ce8d16293", principal))
    step("E8c role outside allow-list (Key Vault Administrator) to policy identity -> expect FAIL", lambda: assign("00482a5a-887f-4fb3-b363-3b7fe8e74483", principal))
    step("E8d allowed role to a CI identity (governance itself) -> expect FAIL", lambda: assign("92aaf0da-9dab-42b6-94a3-d43ce8d16293", governance))
    step("E8e allowed role without principalType -> ?", lambda: arm.put(f"{MG}/{x1}/providers/Microsoft.Authorization/roleAssignments/{uuid.uuid4()}", RA_API, {"properties": {"roleDefinitionId": "/providers/Microsoft.Authorization/roleDefinitions/b24988ac-6180-42a0-ab88-20f7382dd24c", "principalId": principal}}))
    step("E8f allowed role at subscription scope (security sub)", lambda: assign("92aaf0da-9dab-42b6-94a3-d43ce8d16293", principal, f"/subscriptions/{security_sub}"))
    print("role assignments at x1 now:")
    step("E8g list", lambda: show_assignments(f"{MG}/{x1}"))
    for row in list(arm.list(f"{MG}/{x1}/providers/Microsoft.Authorization/roleAssignments", RA_API, **{"$filter": f"principalId eq '{principal}'"})) + list(arm.list(f"/subscriptions/{security_sub}/providers/Microsoft.Authorization/roleAssignments", RA_API, **{"$filter": f"principalId eq '{principal}'"})):
        step(f"E8h delete role assignment {row['name']}", lambda row=row: arm.delete(row["id"], RA_API))
    step("E8i delete policy assignment", lambda: arm.delete(assignment_id, PA_API))

# E9: 役割の定義（カスタムロール）は作れないはず
step(
    "E9 create custom role definition at canary -> expect FAIL",
    lambda: arm.put(
        f"{MG}/{canary}/providers/Microsoft.Authorization/roleDefinitions/{uuid.uuid5(uuid.NAMESPACE_URL, 'alz-exp-role')}",
        "2022-04-01",
        {"properties": {"roleName": "alz-exp-role", "description": "experiment", "type": "CustomRole", "permissions": [{"actions": ["Microsoft.Resources/subscriptions/resourceGroups/read"]}], "assignableScopes": [f"{MG}/{canary}"]}},
    ),
)

# E5: 関連付けを消すと、既定の管理グループへ戻るか
step("E5a unlink identity sub", lambda: arm.delete(f"{MG}/{x1}/subscriptions/{identity_sub}", MG_API))
step("E5b unlink security sub", lambda: arm.delete(f"{MG}/{x1}/subscriptions/{security_sub}", MG_API))
time.sleep(15)
print("identity sub parent after unlink:", parent_of(identity_sub))
print("security sub parent after unlink:", parent_of(security_sub))

# E6: 削除と、同じ名前での作り直し
step("E6a delete grandchild", lambda: arm.delete(f"{MG}/{x2}", MG_API))
step("E6b delete child", lambda: arm.delete(f"{MG}/{x1}", MG_API))
step("E6c recreate same name immediately", lambda: arm.put(f"{MG}/{x1}", MG_API, mg_body("experiment 1 again", canary)))
step("E6d delete again", lambda: arm.delete(f"{MG}/{x1}", MG_API))

print(json.dumps(results, indent=2, ensure_ascii=False))
