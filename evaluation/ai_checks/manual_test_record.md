# AI Manual Test Record

## AI-01 Successful workflow and provenance
- Investigation ID: I-d03e4d4e03e949bf9b41aa19cbb45860
- Model: gemini-3.5-flash-lite
- Result: PASS
- AI draft generation, prefill and human submission succeeded.
- The saved report records llm_used=true and prefill_used=true.
- Generated and prefilled draft IDs match.
- Evidence: AI-01_saved_report.json

## AI-02 Source accuracy and answer support
- Investigation ID: I-d03e4d4e03e949bf9b41aa19cbb45860
- Verification: Manual comparison by the project operator.
- Result: PASS
- Both excerpts match their corresponding original reviews.
- The favorable and unfavorable experience labels match the source texts.
- The final answer preserves both experiences without claiming a product-wide defect.
- Scope: One case containing two reviews; not a general AI accuracy estimate.

## AI-03 No-evidence guard
- Query: battery
- Result: PASS
- The investigation displayed insufficient evidence.
- Evidence Review contained no reviews and offered no AI generation option.
- No evidence review was submitted and no task was created during this test.
- Scope: UI guard verified; no Gemini request was made.

## AI-04 Invalid-key failure and manual fallback
- Result: PASS
- Setup: Restarted the backend with a deliberately invalid Gemini API key.
- AI summary generation displayed a request failure.
- Manual evidence review remained available and was submitted successfully.
- Scope: Invalid-key failure tested. Timeout, quota exhaustion and other provider failures were not separately tested.
