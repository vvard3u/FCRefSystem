package ru.fcref.system.service;

import java.util.List;
import java.util.Map;
import java.util.UUID;
import org.springframework.jdbc.core.JdbcTemplate;
import ru.fcref.system.domain.StageProgress;
import ru.fcref.system.domain.StageTask;

/** Membership of a previously assigned stage is fixed at assignment time. */
public final class TaskCatalog {
    private final JdbcTemplate db;

    TaskCatalog(JdbcTemplate db) {
        this.db = db;
    }

    public List<StageTask> active(String regulationId) {
        return db.query("""
                select id,stage_id,name,description from selection_stage_tasks
                where regulation_id=? and archived_at is null order by stage_id,task_order
                """, (rs, i) -> new StageTask(rs.getString(1), rs.getString(2), rs.getString(3), rs.getString(4)), regulationId);
    }

    public StageTask add(String regulationId, String stageId, String name, String description) {
        StageTask task = new StageTask(UUID.randomUUID().toString(), stageId, name.trim(), description.trim());
        db.update("""
                insert into selection_stage_tasks(id,regulation_id,stage_id,task_order,name,description,created_at)
                select ?,?,?,coalesce(max(task_order),0)+1,?,?,current_timestamp
                from selection_stage_tasks where regulation_id=? and stage_id=?
                """, task.id(), regulationId, stageId, task.name(), task.description(), regulationId, stageId);
        return task;
    }

    public void archive(String regulationId, String taskId) {
        int count = db.update("""
                update selection_stage_tasks set archived_at=current_timestamp
                where id=? and regulation_id=? and archived_at is null
                """, taskId, regulationId);
        if (count != 1) {
            throw new BusinessRuleException("TASK_NOT_FOUND", "Задание не найдено в действующем регламенте");
        }
    }

    public void saveAnswers(StageProgress stage, Map<String, String> answers) {
        if (answers.isEmpty()) {
            return;
        }
        String id = db.queryForObject("select id from stage_attempts where progress_id=? and attempt_number=?",
                String.class, stage.getId(), stage.getAttemptNumber());
        answers.forEach((key, answer) -> db.update("""
                insert into stage_task_results(id,attempt_id,task_id,result) values(?,?,?,?)
                """, UUID.randomUUID().toString(), id, key, answer.trim()));
    }
}
