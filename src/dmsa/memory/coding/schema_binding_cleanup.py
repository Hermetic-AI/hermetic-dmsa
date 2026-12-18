"""兼容旧版清除后遗留的来源绑定，仅在开库迁移事务中执行。"""

# epoch 也会随正常写入递增，不能单靠版本差或原件缺失认定整个分区已清除。
# 先按空分区筛选，再用绑定主键的分区前缀定位，保留已重新写入的分区。
CLEARED_BINDINGS_SQL = """
DELETE FROM source_bindings
WHERE user_id IN (
    SELECT e.user_id FROM scope_epochs AS e
    WHERE typeof(e.epoch)='integer'
      AND NOT EXISTS (SELECT 1 FROM corpus WHERE user_id=e.user_id)
      AND NOT EXISTS (SELECT 1 FROM requests WHERE user_id=e.user_id)
      AND NOT EXISTS (SELECT 1 FROM messages WHERE user_id=e.user_id)
      AND NOT EXISTS (SELECT 1 FROM chunks WHERE user_id=e.user_id)
      AND NOT EXISTS (SELECT 1 FROM scope_claims WHERE user_id=e.user_id)
      AND NOT EXISTS (SELECT 1 FROM temporal_facts WHERE user_id=e.user_id)
)
AND typeof(revision)='integer' AND revision > 0
AND revision < (SELECT epoch FROM scope_epochs WHERE user_id=source_bindings.user_id)
AND NOT EXISTS (SELECT 1 FROM messages WHERE id=source_bindings.message_id);
"""
