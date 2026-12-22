package ru.fcref.system.service;

import java.time.Instant;
import java.util.function.Supplier;
import ru.fcref.system.domain.Candidate;
import ru.fcref.system.domain.EventRecord;
import ru.fcref.system.domain.Invitation;
import ru.fcref.system.domain.SelectionRegulation;
import ru.fcref.system.domain.StageProgress;

/** A single application command, including user and audit writes, executes in one transaction. */
public interface SelectionStore extends SelectionStateRepository {

    <T> T transact(Supplier<T> command);

    SelectionSnapshot load();

    TaskCatalog tasks();

    void initialize(SelectionRegulation regulation);

    void saveChange(EventRecord event, Candidate candidate, Invitation link, SelectionRegulation regulation);

    String replay(String scope, String requestId, String payload);

    StageProgress submission(StageProgress stage, int attempt);

    void remember(String scope, String requestId, String payload, String result, Instant time);
}
