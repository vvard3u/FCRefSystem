package ru.fcref.system.api;

import static org.assertj.core.api.Assertions.assertThat;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.springframework.http.ResponseEntity;
import ru.fcref.system.service.BusinessRuleException;

class ApiErrorContractTest {

    private final ApiExceptionHandler handler = new ApiExceptionHandler();

    @ParameterizedTest
    @CsvSource({"VALIDATION_RESULT,400", "REGULATION_EMPTY,400", "ACCESS_DENIED,403",
            "CANDIDATE_NOT_FOUND,404", "VOTE_ALREADY_CAST,409"})
    void exceptionKeepsCodeAndMessageInJson(String code, int status) throws Exception {
        BusinessRuleException error = new BusinessRuleException(code, "Проверка");
        ResponseEntity<ApiExceptionHandler.ApiError> response = handler.handleBusinessRule(error);
        assertThat(response.getStatusCode().value()).isEqualTo(status);
        ApiExceptionHandler.ApiError body = response.getBody();
        assertThat(body).isNotNull();
        assertThat(body.asMap()).isEqualTo(Map.of("code", code, "message", error.getMessage()));
        ObjectMapper mapper = new ObjectMapper();
        assertThat(mapper.readTree(mapper.writeValueAsBytes(body))).isEqualTo(mapper.valueToTree(body.asMap()));
    }

    @Test
    void malformedCommandReturnsBadRequest() {
        var result = handler.handleBadRequest(new IllegalArgumentException("Invalid"));
        assertThat(result.getStatusCode().value()).isEqualTo(400);
        assertThat(result.getBody()).isEqualTo(new ApiExceptionHandler.ApiError("BAD_REQUEST", "Invalid"));
    }
}
