# Stock Automation Codex 세션 간 공동 인수인계

> 목적: 회사 PC의 Codex와 집 PC의 Codex가 같은 프로젝트를 번갈아 작업할 때 변경
> 내용, 검증 결과, 남은 위험과 다음 작업을 정확하게 전달한다.  
> PC-D 프로젝트 경로: `D:/Test/stock-automation`
> PC-C 프로젝트 경로: `C:/Test/stock-automation`
> 최초 작성일: 2026-10-12 KST

## 0. PC alias와 경로

| alias | 구분 | 워크스페이스 | 주요 역할 |
|---|---|---|---|
| `PC-D` | 현재 PC | `D:/Test` | 코드·문서·설계·인수인계 |
| `PC-C` | 타 PC | `C:/Test` | 실행·Docker·키움 모의·AWS |

모든 새 `세션 전달 기록` 제목에 작업한 PC alias를 반드시 기록한다.
경로는 문서의 PC별 경로를 따르고, 코드에 `C:` 또는 `D:` 절대경로를
하드코딩하지 않는다. alias 도입 전 기록의 `현재/회사 PC`는 `PC-D`,
`다른/집 PC`는 `PC-C`로 해석한다.

## 1. 사용 규칙

각 Codex는 작업을 시작할 때 이 문서를 먼저 읽고 실제 프로젝트 파일과 비교한다.
문서만 믿지 말고 코드와 테스트로 다시 확인한다.

작업을 마칠 때는 아래 `세션 전달 기록` 맨 위에 새로운 기록을 추가한다. 기존 기록은
삭제하거나 고치지 않는다. 잘못된 기록이 있으면 새 기록에서 정정한다.
10절에는 위치 기준 최근 5개 기록만 둔다. 6번째가 되는 기록은 같은 commit에서 원문 그대로
`docs/운영 검증/공동_인수인계_세션기록_보관.md`의 `보관 기록` 맨 위로 옮긴다. 이동은 저장소
루트에서 `python stock-automation/tools/handoff_archive.py rotate`로 하고 `PASSED`를 확인한다. 원문 이동은
삭제가 아니며, 어느 파일에서도 기록 내용을 수정·요약·재정렬하지 않는다.

**사용자 상시 요청:** 코드·문서 작업이 끝난 모든 세션은 사용자의 추가 요청을
기다리지 말고 이 문서의 `세션 전달 기록` 맨 위에 결과를 기록한다.

반드시 기록할 내용:

- 작업한 PC 또는 환경
- 작업 날짜와 종료시각
- 사용자가 요청한 목표
- 실제 변경 파일
- 구현한 기능
- 실행한 테스트와 결과
- 실패했거나 확인하지 못한 사항
- 남아 있는 위험
- 다음 Codex가 가장 먼저 할 일
- 실거래 활성화 여부

절대로 기록하지 않을 내용:

- 키움 App Key와 Secret
- AWS Access Key와 Secret Key
- AWS 로그인 토큰
- 실제 계좌번호와 비밀번호
- 텔레그램 bot token과 chat ID
- OpenDART API 키
- 개인 이메일·전화번호 등 개인정보

비밀값은 이 문서, 코드, Git, ZIP, GPT 대화에 넣지 않는다.

## 2. 작업 권한 경계

현재 허용된 작업:

- 코드 분석과 수정
- 로컬 테스트
- 가짜 키움 응답을 이용한 주문·체결 테스트
- 모의투자 연결과 AWS 모의환경 준비
- 실거래 안전 기능 개발
- 실거래용 인프라 템플릿 작성
- SABU Trading Console 개선

현재 허용되지 않은 작업:

- 실제 키움 계좌 주문 제출
- 실제 보유종목 매수·매도
- `LIVE_ORDER_ENABLED=1` 설정
- 비상정지 해제
- AWS 실거래 예약 활성화
- 실제 계좌 Secret 연결
- 사용자 확인 없는 비용 발생 배포

실제 주문은 안전 기능·통합 테스트·소액 검증 계획이 완성된 뒤 사용자가 별도로 명시적
승인할 때만 가능하다.

## 3. 공통 기준 문서

새 Codex는 다음 문서를 우선순위대로 확인한다.

1. `<WORKSPACE>/AGENTS.md`
2. `PC-C_단독진행_전체인수인계.md`
3. `<WORKSPACE>/stock-automation/README.md`
4. 이 문서 `Codex_세션간_공동_인수인계.md`
5. `주식_자동매매_사용자_준비_가이드.md`
6. `실거래_개발_후속_Codex_프롬프트.md`
7. `집에_가져갈_주식자동매매_파일목록.md`
8. `Codex_슬래시_명령어_최신가이드.md`
9. `<WORKSPACE>/docs/프로그램 설계/`의 설계 문서

내용이 충돌하면 실제 코드와 `AGENTS.md`를 기준으로 판단하고 충돌 사실을 사용자에게
알린다.

## 4. 프로젝트 폴더 구조

```text
<WORKSPACE>/
├─ AGENTS.md
├─ Codex_슬래시_명령어_최신가이드.md
├─ .dockerignore
├─ stock-automation/
└─ Kiwoom-REST-API/
```

`stock-automation`과 `Kiwoom-REST-API`는 형제 폴더여야 한다. Docker 빌드는
PC-D는 `D:/Test`, PC-C는 `C:/Test`를 Docker 빌드 컨텍스트로 사용한다.

## 4-1. PC별 역할

### PC-D(현재 PC)

- 코드 검토와 설계 논의
- Markdown 문서와 인수인계 관리
- 안전규칙 검토
- 실행 결과 분석
- 실행할 수 없는 명령을 실행했다고 주장하지 않음

현재 PC는 프로그램 실행 환경으로 사용하지 않는다. 이 PC에서 테스트·Docker·AWS
명령을 실행할 수 없는 경우 결과를 추측하지 않고 `미실행`으로 기록한다.

### PC-C(타 PC)

- Python 전체 테스트의 기준 환경
- Docker 이미지 빌드와 로컬 UI 실행
- 키움 모의 API 읽기 연결검사
- AWS CLI 로그인과 AWS 모의환경 배포
- CloudWatch·S3·DynamoDB·텔레그램 통합검증
- 향후 실거래 안전 기능의 테스트 환경

실행 성공 여부는 다른 PC의 실제 명령 출력으로만 확정한다. 다른 PC에서 실행한
명령·결과·시각을 세션 전달 기록에 남긴다. API 키와 계좌정보는 기록하지 않는다.

### 전달 원칙

- 현재 PC에서 수정한 코드는 다른 PC에서 전체 테스트를 통과해야 완료로 확정한다.
- 다른 PC에서 변경한 코드는 프로젝트 파일과 공동 인수인계를 함께 현재 PC로 가져온다.
- 두 PC의 파일이 다르면 최신 수정시각만 보고 덮어쓰지 않고 차이를 비교한다.
- AWS와 실행 상태의 최종 근거는 다른 PC의 실제 로그다.

## 5. 현재 공통 기준 상태

2026-10-12 문서 작성 시점 기준이며 새 세션에서 반드시 재검증한다.
이 절의 항목과 테스트 수는 이후 갱신되지 않았다. 최신 상태는 10절 최근 기록과
`PC-C_단독진행_전체인수인계.md` 상단 최신 보완 절, 실제 코드·테스트로 확인한다.

### 구현된 항목

- 종가배팅 분석·모의매매 엔진
- KRX 14:50, 15:10, 15:20 예약 단계
- 다음 거래일 09:05 점검과 09:10 잔여 수량 청산
- 프로그램의 NXT 가능 종목 KRX 종가배팅 제외 필터 유지. 단, 2026-10-20 사용자 지시로 대화상 분석·추천에는 NXT 종목도 포함하며 프로그램 설정 변경을 뜻하지 않는다.
- 비상 손절 기준 최대 계획손실 계산
- 검증된 당일 촉매 필수 필터
- 5분봉 확인 손절
- S3·DynamoDB·텔레그램을 사용하는 AWS 모의 구조
- 중기전략과 종가배팅 자금·원장 분리
- 종목별 코스피·코스닥 약세 감점·그룹 급락 진입 차단
- 키움 당일 기관·프로그램 수급 연동(외국인 미사용)
- 종가배팅·중기와 분리된 `DAY_TRADE` 단타 기본 모의엔진
- 수동 실주문 CLI 골격
- 주문내용 해시·승인 유효시간·중복 제출 방지 골격
- 키움 실계좌 지문 고정과 기존 키움 보유수량의 1회성 보호 기준선 골격
- 키움 주문번호별 부분체결·완전체결·취소·거부 상태 분류
- 누적 체결량 증가분만 원자적으로 반영하는 프로그램 보유수량 원장
- 키움 읽기 API를 사용하는 단타 단발 모의 스캔과 대시보드 전략 구분 표시
- 전략별 모의·실거래 독립 다중선택 UI와 DynamoDB 설정 형식(현재 변경 잠금)
- 모의·실거래를 분리한 일별 총자산 추이 그래프와 `EQUITY#<MODE>#<날짜>` 형식
- 최근 매수·매도·NO_TRADE의 판단 근거를 한글로 표시하는 UI
- 단타 단발 AWS 실행의 S3·DynamoDB 저장 경로(자동 반복 스케줄 없음)
- 거래일 15:50 일일 총자산 집계 작업과 기본 비활성 AWS 예약 템플릿
- `SABU Trading Console` PC·모바일 읽기 전용 UI
- UI의 실거래 준비상태 `안전조건 미충족` 잠금

### 마지막으로 확인된 테스트

```text
전체 단위 테스트: 132개 통과
Python compileall: 통과
JavaScript 문법검사: 통과
PC·모바일 브라우저 렌더링: 확인
```

테스트 명령:

```powershell
Set-Location <PC별 stock-automation 경로>
$env:PYTHONPATH = "src"
python -m unittest discover -s tests -v
python -m compileall -q src tests
```

### 아직 완료되지 않은 항목

- 키움 주문 취소 요청 API와 장시간 미체결 자동 처리
- 키움 주문·체결·잔고 대사의 실제 모의/실계좌 통합검증
- 재시작 후 진행 중 주문 복구
- 계좌 지문 고정의 실제 키움 계좌 통합검증
- 불일치 자동 비상정지
- 실거래 전용 AWS 인프라 분리
- 촉매 자동수집
- AWS 모의환경 실제 배포와 5거래일 통합검증
- Cognito·HTTPS가 적용된 대시보드 인터넷 배포
- 대시보드의 실제 AWS 예약 상태와 CloudWatch 오류 연동
- Cognito 인증 기반 실행모드 설정 저장 API와 실제 런타임 모드 라우팅
- 일일 총자산 집계 작업의 실제 키움 현재가·DynamoDB 통합검증
- 단타 단발 AWS 실행의 실제 S3·DynamoDB·대시보드 통합검증
- 단타 AWS 실행은 현재 방침상 상시감시·반복 스케줄 없이 단발 실행만 유지

## 6. 우선 작업 순서

1. 현재 프로젝트 파일 누락 확인
2. 기존 테스트 전부 실행
3. 실거래 코드 위험 감사
4. 계좌 고정과 기존 보유종목 보호 구현
5. 프로그램 체결수량 전용 원장 구현
6. 주문 상태 머신과 부분체결·취소 구현
7. 키움 잔고 대사와 비상정지 구현
8. 대시보드 안전상태 연동
9. 모의·실거래 인프라 분리 템플릿 작성
10. 전체 테스트와 문서 갱신
11. AWS 모의배포
12. 거래일 5일 이상 모의운용

실거래 활성화는 위 작업과 별개의 사용자 승인 단계다.

## 7. 세션 시작 체크리스트

새 Codex는 작업 전에 다음을 확인한다.

- [ ] `AGENTS.md`를 읽었다.
- [ ] 이 공동 인수인계의 최신 기록을 읽었다.
- [ ] 현재 PC의 프로젝트 파일을 직접 확인했다.
- [ ] `stock-automation`과 `Kiwoom-REST-API`가 함께 있다.
- [ ] 기존 테스트를 실행했다.
- [ ] Git 또는 파일 변경 상태를 확인했다.
- [ ] 이전 PC의 미완성 변경이 있는지 확인했다.
- [ ] 실제 주문과 실계좌 연결이 비활성화되어 있다.
- [ ] 이번 세션의 작업 범위를 사용자에게 짧게 알렸다.

## 8. 세션 종료 체크리스트

- [ ] 변경한 파일을 모두 기록했다.
- [ ] 새 기능의 테스트를 추가했다.
- [ ] 기존 전체 테스트를 다시 실행했다.
- [ ] 실패한 테스트를 숨기지 않았다.
- [ ] 실제 주문을 실행하지 않았음을 확인했다.
- [ ] 실거래 잠금 상태를 확인했다.
- [ ] 남은 위험을 기록했다.
- [ ] 다음 Codex가 처음 할 작업을 한 문장으로 기록했다.
- [ ] 아래 전달 기록에 새 항목을 추가했다.
- [ ] 프로젝트와 이 문서를 함께 다음 PC로 복사했다.

## 9. 세션 전달 기록 작성 양식

새 기록을 10절 바로 아래, 가장 위에 추가한다. 추가 후 6번째가 된 기록은 보관 파일로 옮긴다.

```markdown
### YYYY-MM-DD HH:MM KST — [작업 PC alias] → [다음 PC alias]

- 작업 PC alias: `PC-D` 또는 `PC-C`
- 작업 경로:
- 요청 목표:
- 완료한 작업:
- 변경 파일:
  - `경로`
- 추가·변경 테스트:
- 전체 테스트 결과:
- 수동 검증 결과:
- 실패·미확인 사항:
- 남은 위험:
- 실거래 상태: `비활성화 / 비상정지 ON / 실제 주문 없음`
- 다음 Codex의 첫 작업:
- 사용자에게 확인받을 사항:
- 전달 파일 버전 또는 복사시각:
```

## 10. 세션 전달 기록

최근 5개 기록만 이 절에 유지한다. 이전 기록은 원문 그대로 [보관 파일](docs/운영%20검증/공동_인수인계_세션기록_보관.md)로 옮겼다.

### 2026-11-02 14:50 KST — PC-C / Claude → PC-D / 실거래 사전 승인 검증 계획 코드(실주문 없음, PC-D 검토 요청)

- 사용자 승인("사전 승인 기능 개발 진행"): 평일 저녁에만 작업 가능하므로 R1~R3를 전날 저녁 승인 → 장중 단발 실행으로 바꾸는 코드를 PC-C에서 작성. **안전장치 설계 변경이므로 PC-D 검토 필수.**
- 새 `src/stock_automation/live_plan.py`: `BrokerTestPlan`(계좌 별칭, 거래일, 20분 창 시작, 취소용·체결용 서로 다른 6자리 코드, 가격 상한 ≤20,000, 취소 대기 30~180초), SHA-256·`plan_id`, `validate_plan`(평일, 09:10~15:10), KRX 호가 단위 `tick_size`/`tick_floor`/`tick_ceil`, `step_limit`(R1 −5%, R2 +0.3% 올림이되 +0.5% 상한·현재가 하한, R3 −0.5%), `LivePlanStore`(`LIVE_PLAN#` write-once 승인, APPROVED→RUNNING 1회 claim, 종료 기록), `run_plan`(창·sha·상태·비상정지 OFF 확인 → R1 제출·대기·감독 취소 → R2 체결 → R3 프로그램 1주 매도, 예외 포함 모든 결과에서 비상정지 ON).
- `live_cli.py`: `plan_build`(AWS·키움 호출 없음), `plan_approve`(confirm=sha, 승인 별칭, 창 시작 전, write-once), `plan_run`(`--confirm RUN_APPROVED_BROKER_TEST_PLAN`, `LIVE_ORDER_ENABLED=1`; 단계마다 `build_order_intent`→`create_pending`→계획 승인으로 `UserApproval`→실행 잠금→기존 `_execute_locked`). `_execute_locked`에 선택 `policy` 인자 추가(기본 동작 동일). 정책은 계획 실행 때만 `allowed_strategies`에 `BROKER_TEST` 추가. `cli.py`에 `live-plan-build`·`live-plan-approve`·`live-plan-run`.
- 테스트 새 `tests/test_live_plan.py` 15개: 호가 단위·R2 슬리피지(1,000~20,000원 전 구간), 위험 계획 거부 9종, write-once·1회 claim, 정상 3주문·비상정지 ON, R2 미체결 시 R3 없음, 감독 비상정지·승인 거부 시 중단, 가격 상한·프로그램 수량, 창 밖·비상정지 ON·재실행·sha 변조 거부, 예외 시에도 비상정지 ON·FAILED, 기본 정책의 `BROKER_TEST` 거부, CLI 승인 조건. 처음 실행에서 19,950원(호가 경계) R2가 +0.501%가 되는 실제 결함을 찾아 수정.
- 검증(PC-C): 실거래 관련 6모듈 63개 OK 후 전체 **515개 OK(skip 2)**, `compileall` 통과, `git diff --check` 통과.
- 문서: 새 `docs/운영 검증/2026-11-02_실거래_사전승인_검증계획.md`, README 실거래 절 1문단.
- 미작성·남음: 실거래 템플릿의 검증일 한정 `LiveOrderEnabled="1"`·1회 예약·사설망 경로(중계 서버가 켜지는 모의 운용 날 14:45~15:05 권장), 키움 실계좌 키 허용 IP 등록, 잠긴 스택 배포·Secret·기준선, A5. 실제 키움 응답으로 `run_plan` 미검증.
- 실거래 상태: LIVE_ORDER_ENABLED·kill switch·실계좌 Secret·AWS 변경 없음, 실제 주문 없음.

### 2026-11-02 15:00 KST — PC-C / Claude → PC-D / 웹 대시보드 epoch 반영 완료, 실주문 검증 시간 제약

- 사용자가 관리자 CloudShell에서 `runtime/paper_web_200k_admin.py` 실행: `WEB_STACK_STATUS=UPDATE_COMPLETE`, `WEB_EPOCH_UPDATED`. 작업 계정 재조회: 스택 `UPDATE_COMPLETE`, Lambda 코드 해시 = 새 패키지, `PAPER_WALLET_EPOCH=200K-20261103`, `LIVE_ORDER_ENABLED=0`. 정적 파일 변경 없음(재게시 안 함).
- **사용자 제약(실거래 준비에 중요):** 평일에는 퇴근 후 저녁에만 작업 가능. 증권사 검증 계획 R1~R3(정규장 1주 주문·취소)를 사람이 장중에 승인·실행하는 현재 방식은 불가. PC-C 권장안: 전날 저녁 범위를 좁힌 사전 승인(종목·1주·가격 상한·실행 시각·주문 수) → 다음 날 장중 AWS 단발 실행 → 저녁 결과 확인. 현재 코드의 승인 유효 300초 구조를 바꾸는 **안전장치 설계 변경**이라 PC-D 설계·테스트와 사용자 별도 승인 필요. NXT 애프터마켓은 KRX 경로를 검증하지 못하고 NXT 주문 금지 규칙과 충돌해 비권장. 사용자 결정 미정, 11/10 판정 전까지.
- 실거래 상태: 변경 없음, 실제 주문 없음.

### 2026-11-02 14:40 KST — PC-C / Claude → PC-D / 운영 도구 v3 지원·이미지 스캔·웹 대시보드 준비

- 사용자 요청 "다 진행": 아래 14:00 기록의 남은 ⑤~⑧.
- ⑦ 코드: `tools/paper_operations.py` — `BATCH_STACKS`(v2·v3) 허용, `--batch-plan` 인자, 기본 batch 계획 `runtime/paper-batch-plan-20261102-200k.json`. `tools/paper_batch_checks.py` — 스택 이름 v2·v3 허용. 테스트 `test_paper_operations.test_v3_batch_stack_is_accepted_and_other_stacks_rejected`, `test_paper_batch_checks.test_only_the_v2_and_v3_batch_stacks_are_accepted` 추가. 실제 `status`(읽기만)로 새 batch `ARMED`·HALT/STOP 없음·지갑 `#200K-20261103` NOT_CREATED·서버 stopped 확인. 로컬 계획 파일 status를 `ARMED_IN_AWS`로 표시(Git 제외). **stop은 작업 계정 S3 쓰기 권한이 없어 여전히 관리자 필요** — 권한 추가 여부는 사용자 결정.
- 작업지시서 머리에 11/02 실제 실행 결과·stop 권한 주의 추가.
- ⑧ 스캔: grype 0.120.1, DB 2026-10-18 빌드(자동 갱신 끔), `runtime/grype-paper-20261102.json`. 고유 94(Critical 2·High 26·Medium 32·Low 9·Negligible 25) — 직전 배포 이미지(10/20) 스캔과 동일, 새 High/Critical 0. 최신 DB 재검사는 미실행.
- ⑥ control Lambda: 배포 이후 변경(`fcf0930`)은 텔레그램 알림 한국어 설명뿐. 운용 중 서버 제어 함수 교체 위험이 더 커 **11/10 이후 반영**으로 판단.
- ⑤ 웹: 배포 템플릿 차이는 `PaperWalletEpoch` 파라미터·환경변수뿐, 정적 파일 변경 없음, Lambda 파일 2개(`dashboard.py`·`paper_wallet.py`) 변경. 패키지 `runtime/paper-web-package-20261102`, 관리자 스크립트 `runtime/paper_web_200k_admin.py`(zip을 `config/web/<sha>.zip`에 올리고 스택 갱신, 코드 해시·`PAPER_WALLET_EPOCH`·`LIVE_ORDER_ENABLED=0` 확인). **관리자 실행 대기.**
- 검증(PC-C): 전체 501개 OK(skip 2), `compileall` 통과, `validate_paper_infrastructure.py` PASS(11개), `git diff --check` 통과.
- 실거래 상태: 변경 없음, 실제 주문 없음.

### 2026-11-02 14:00 KST — PC-C / Claude → PC-C·PC-D / 20만 원 5회 새 운용 ARMED(11/03 진입부터)

- 아래 12:40 기록의 남은 ④ 완료. 관리자 스크립트 `runtime/paper_batch_200k_admin.py`(생성기 `runtime/make_batch_admin_20261102.py` = `batch_admin_core.py` 검토·등록·`DEPLOYMENT_CHECK`·`--arm` 그대로 + 앞단 v3 스택 갱신 1단계). 템플릿이 51,200B를 넘어 스크립트가 같은 템플릿을 `validation/batch-template/<새 batch_id>.json`에 올리고 `TemplateURL`로 갱신. 사용자가 관리자 CloudShell에서 `--arm` 실행: `STACK_STATUS=UPDATE_COMPLETE` → `DEPLOYMENT_VERIFIED; predecessor success remains pending` → `BATCH_200K_ARMED; 15/15 verified`.
- 작업 계정 재조회(S3 읽기만): 새 batch `ARMED`(plan_sha256 일치), 저장 계획 해시 일치, 옛 v3 `STOP` 유지. 첫 진입 11/03, 자본 200000, epoch `200K-20261103`. 스택 갱신으로 옛 v3 예약은 새 예약(11/03~11/10 범위)으로 바뀌어 오늘 14:40 옛 단계는 실행되지 않는다.
- 일정: 11/03 09:45 GATE → 15:20 진입 판단 … 11/09 진입, 11/10 09:40 마지막 보고. 첫 GATE는 parent(v3 4회차) 완료·STOP·차단 기록 규칙을 실제로 다시 검사한다.
- 남음: ⑤ 웹 대시보드 스택 `PaperWalletEpoch`(미반영이면 대시보드가 60만·20만 지갑 합산 표시, 운용 영향 없음) ⑥ control Lambda 갱신 여부 미판단(이번 배포에 미포함) ⑦ PC-D: `tools/paper_operations.py`·`tools/paper_batch_checks.py`의 v2 고정 → v3·새 계획 지원과 테스트, 작업지시서 2-3 stop 절차 정정 ⑧ 새 이미지 취약점 스캔 미실행. `status` 도구가 새 batch를 못 읽으므로 당분간 텔레그램과 위 읽기 스크립트로 확인.
- 실거래 상태: 변경 없음. LIVE_ORDER_ENABLED·kill switch·실계좌 Secret·실주문 없음. 코드 변경 없음(runtime 도구만, Git 제외).

### 2026-11-02 12:40 KST — PC-C / Claude → PC-C / 20만 원 새 운용 배포 중간 상태(사용자 외출로 중단)

- 완료 ① 이미지: `main` `96f70bb`를 `--provenance=false`로 빌드, 작업 계정으로 ECR 게시(push exit 0), digest 재다운로드·rootfs·소스 41개·CLI 확인. 증거 `runtime/ecr-paper-20261102-result.json`(도구 `runtime/upload_ecr_paper_20261102.py`). **취약점 스캔(grype) 미실행.**
- 완료 ② 앱 스택: 배포 템플릿과 저장소 `cloudformation.yaml` 차이는 20만 원 전환분뿐(읽기 비교 `runtime/review_app_template_20261102.py`). 변경 세트 = TaskDefinition 교체 + SchedulerRole·예약 11개 대상 참조만, 실행 후 `UPDATE_COMPLETE`. 새 작업 정의 리비전 6: 새 이미지, `STARTING_CASH=200000`, `PAPER_WALLET_EPOCH=200K-20261103`, demo, `LIVE_ORDER_ENABLED=0`, 비루트·읽기 전용. Core/NXT 예약·공인 IP DISABLED 유지. 증거 `runtime/paper-app-200k-update-20261102.json`.
- 완료 ③ 계획(로컬·AWS 읽기만): `runtime/prepare_paper_batch_20261102.py` → `paper-batch-plan-20261102-200k.json`·`paper-batch-console-20261102-200k.yaml`(51,319B, 인라인 한도 초과라 **관리자 콘솔 파일 업로드** 필요)·`paper-batch-immutable-plan-20261102-200k.json`. parent `stopped_batch_session` v3 index 3(S3 저장 계획 해시 일치 확인), 진입 11/03·04·05·06·09, 청산 마지막 11/10. 오프라인 검사 PASS·cfn-lint 0(`runtime/check_paper_batch_20261102.py`; 저장소 `paper_batch_checks.py`·`paper_operations.py`는 스택 이름 v2 고정이라 메모리에서만 대체).
- 남음 ④ 관리자: v3 스택을 위 콘솔 템플릿으로 갱신(`PilotState` DISABLED) → 관리자 검토 스크립트(10/23 `paper_batch_v3_admin.py` 방식, 새 payload로 생성 필요)로 계획 등록·`DEPLOYMENT_CHECK` → `--arm`. 관리자 스크립트는 첫 진입일 09:35 전에만 동작. **11/03 09:35 전에 끝나지 않으면 진입일을 미룬 계획을 다시 만든다**(사용자는 11/03 09~14시 작업 불가). ⑤ 웹 대시보드 `PaperWalletEpoch`(운용 시작과 무관, 나중에). ⑥ control Lambda 갱신 여부 판단.
- 현재 AWS 상태: v3 STOP 저장, v3 예약은 켜진 채(오늘 14:40부터 `BATCH_MANUALLY_STOPPED` 차단 알림 예상). 앱 스택은 20만 원 설정이나 정기 예약 모두 OFF라 실행 없음. 실거래 변경·실제 주문 없음.
- 미커밋: 이 문서·보관 파일. 저장소 도구(`paper_operations.py`·`paper_batch_checks.py`)의 v3 미지원은 PC-D 수정 대상.

## 11. 다른 PC에서 이 PC로 돌아올 때 사용할 프롬프트

```text
첨부한 Codex 세션 간 공동 인수인계에서 가장 최신 전달 기록을 먼저 읽어줘.
너의 PC alias를 `PC-C`로 기록하고, 그 기록에 적힌 변경 내용을
C:/Test/stock-automation 코드와 테스트로 재검증해줘.
다른 PC에서 수정한 파일을 임의로 되돌리지 말고, 충돌이나 미완성 변경이 있으면 먼저
보고해줘. 실제 주문과 실계좌 연결은 계속 비활성화한 상태로 작업을 이어가줘.
작업이 끝나면 같은 문서의 세션 전달 기록 맨 위에 이번 결과를 추가해줘.
```

## 12. 이 PC에서 다른 PC로 보낼 때 사용할 프롬프트

```text
이 프로젝트는 두 PC의 Codex가 번갈아 작업한다. 첨부한 공동 인수인계 문서의 최신
기록과 AGENTS.md를 먼저 읽고 실제 코드로 확인해줘. 기존 변경을 보존하고, 이번
세션에서 수정한 파일·테스트·미완성 위험을 작업 종료 전에 공동 인수인계에 추가해줘.
이 PC의 alias는 `PC-C`, 기본 워크스페이스는 `C:/Test`로 기록해줘.
실계좌 주문은 실행하지 말고 실거래 안전 기능의 코드와 테스트만 진행해줘.
```

## 13. 충돌 처리 규칙

두 PC에서 같은 파일을 각각 수정했다면 한쪽 파일로 덮어쓰지 않는다.

1. 두 복사본의 수정시각과 변경내용을 확인한다.
2. 각각 별도 백업한다.
3. 차이를 비교한다.
4. 안전 관련 변경은 이유를 확인한 뒤 병합한다.
5. 병합 후 전체 테스트를 실행한다.
6. 충돌과 선택한 해결방법을 전달 기록에 남긴다.
7. 10절이나 보관 파일에서 기록이 충돌하면 양쪽 기록을 모두 원문대로 보존해 합친다.
   충돌 표시를 제거한 뒤 `python stock-automation/tools/handoff_archive.py rotate`로
   6번째 이후 기록을 다시 보관 파일로 옮기고 `PASSED`를 확인한다. 이 도구는 충돌 표시가
   남아 있으면 이동하지 않고 실패한다.

테스트가 통과한다는 이유만으로 다른 PC의 안전장치를 삭제하지 않는다.

## 14. 실거래 관련 최종 상태 표현

실거래 준비를 보고할 때는 다음 다섯 항목을 항상 분리한다.

```text
LIVE CODE SAFETY: 미완성/완성
LIVE TESTS: 미실행/통과/실패
LIVE AWS DEPLOYMENT: 미배포/배포
LIVE ORDER SUBMISSION: 없음/있음
KILL SWITCH: ON/OFF
```

`코드 완성`과 `실거래 활성화`를 같은 의미로 사용하지 않는다.
