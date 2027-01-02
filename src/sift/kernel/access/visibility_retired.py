# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

TRIGGERS: tuple[str, ...] = (
    "vis_folders_name_before",
    "vis_recompute_fold_before",
    "vis_recompute_fold_answers_things",
    "vis_recompute_fold_read",
    *(f"vis_recompute_fold_answers_{at}" for at in range(5, 9)),
    *(
        f"vis_recompute_{step}_{part}"
        for step in ("touch", "fold_read", "fold_before", "was")
        for part in ("things", "links")
    ),
    "vis_recompute_take",
    "vis_recompute_give",
    "vis_stats_insert",
    "vis_stats_delete",
    "vis_stats_update",
    "vis_accounts_platform",
    "vis_platforms_parent",
    "vis_acl_grants_insert_platform",
    "vis_acl_grants_delete_platform",
    "vis_acl_grants_update_platform",
    "vis_platform_user_state_insert",
    "vis_platform_user_state_delete",
    "vis_platform_user_state_update",
    "vis_accounts_site",
    "vis_accounts_site_before",
    "vis_accounts_delete_before",
    "vis_asset_accounts_insert",
    "vis_asset_accounts_insert_before",
    "vis_asset_accounts_delete",
    "vis_asset_accounts_delete_before",
    "vis_asset_accounts_update",
    "vis_asset_accounts_update_before",
    *(
        f"vis_{table}_{verb}{half}"
        for table in ("asset_tags", "asset_people", "collection_items")
        for verb in ("insert", "delete", "update")
        for half in ("_plain", "")
    ),
)
