package fabric.allow

reasons := [reason |
  checks := [
    {"cond": input.destructive == true, "reason": "destructive action"},
    {"cond": input.public_deploy == true, "reason": "public deployment"},
    {"cond": input.license_risk == true, "reason": "potential licensing/IP risk"},
    {"cond": input.estimated_cost_usd >= 10, "reason": "high external spend"},
    {"cond": input.action_type == "prod_database_change", "reason": "production-sensitive action"},
    {"cond": input.action_type == "repo_create", "reason": "repository creation"},
    {"cond": input.action_type == "repo_push", "reason": "repository write operation"},
    {"cond": input.action_type == "repo_pr_create", "reason": "repository pull request operation"}
  ]
  check := checks[_]
  check.cond
  reason := check.reason
]

allow := {
  "requires_approval": count(reasons) > 0,
  "reasons": reasons,
}
