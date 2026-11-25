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

### 2026-11-25 19:40 KST — PC-C → PC-C / PC-D

- 작업 PC alias: `PC-C`
- 작업 경로: `C:\Test`
- 요청 목표: 키움 상시 모의투자 3개월 재신청(`2027-02-25` 만료) 및 AWS 모의 시크릿 교체 확인, 계산식 4종 보완 반영, `closing-v0.3.2` Docker 이미지 빌드·ECR 업로드·앱 스택 업데이트, `11/26` 시작 새 5회 모의 batch 계획·관리자 CloudShell 무장(`ARMED`) 완료
- 완료한 작업:
  - **1. 키움 모의투자 재신청 및 AWS Secrets Manager 갱신 확인**:
    - 사용자가 3개월(`2027-02-25` 만료) 모의투자 App Key/Secret을 발급받고 `upload_paper_secrets.py --update-kiwoom-demo`로 업로드 완료.
    - `DescribeSecret`(비밀값 미조회)로 `stock-automation-paper/kiwoom-demo-ow4CYm`의 `LastChangedDate = 2026-11-25 19:13:02 KST`, `DeletedDate = None` 확인.
  - **2. 계산식 4종 보완 구현 및 검증 (`closing-v0.3.2`)**:
    - `config.py`: `maximum_ma5_distance_pct`를 `8.0% → 11.0%`로 조정하여 정배열 종목이 당일 `+7~8%` 돌파 시 탈락하는 왜곡 해소.
    - `indicators.py`: `five_min_volume_ratio` 계산 시 미완성 마지막 5분봉으로 인한 과소평가를 막기 위해 `max(mean(intraday[-3:]), mean(intraday[-4:-1]))`을 사용하고, `breakout_holds` 기준선 윈도우를 `intraday[-25:-6]`(최근 30분 돌파·눌림 구간 제외) 및 `close >= breakout_level * 0.998`로 보정.
    - `engine.py`: 장중 거래량 점수에서 일간 거래량 배율(`min(q.volume_ratio, 1.5)`)을 하한 보조로 반영하고, `last_hour_return_pct`가 `+4.0%` 초과(`4.0% ~ 8.0%`)일 때 즉시 `0점`이 되는 절벽을 `8.0 - last_hour_return` 선형 감쇠로 완화(과거 24개 스냅샷 재검증 시 `11/12 267850 아시아나IDT` `15:10` 점수가 `59.16 → 63.16점`으로 정상 통과하며 `15:20` 막판 급락 시에는 여전히 안전하게 탈락).
  - **3. `closing-v0.3.2` Docker 이미지 빌드·ECR 업로드·앱 스택 갱신**:
    - `stock-automation:paper-20261125` 빌드(`--provenance=false --sbom=false`) → `runtime/upload_ecr_paper_20261125.py`로 ECR 업로드 및 digest 다운로드·42개 소스 해시·CLI 검증 통과(`runtime/ecr-paper-20261125-result.json`).
    - `runtime/update_app_image_20261125.py`로 `stock-automation-paper` 앱 스택 `ImageUri` 업데이트 완료(`UPDATE_COMPLETE`, TaskDefinition 리비전 `8`, 정기 스케줄 `DISABLED` 유지, `demo`, `LIVE_ORDER_ENABLED=0`).
  - **4. `11/26` 시작 새 5회 모의 batch 준비 및 관리자 CloudShell `ARMED` 완료 (`11/26, 11/27, 11/30, 12/01, 12/02` 진입, `12/03` 최종 청산)**:
    - `infra/paper_batch.py` 및 `infra/paper-five-session-batch.yaml`: 이전 batch가 중간 회차에서 `HALT`된 뒤 마지막 회차 `REPORT_AM`까지 `open_positions=0, network_stopped_and_idle=True`로 깨끗하게 종료되고 운영자가 `STOP.json`(`reconciled_halt: True`)으로 펜싱한 경우, 마지막 완료 회차(`index 1: 2026-11-12`)와 최종 `REPORT_AM`의 `ledger_digest`를 대조해 이어 시작할 수 있도록 보강.
    - `runtime/prepare_paper_batch_20261125.py`, `runtime/check_paper_batch_20261125.py`, `runtime/make_batch_admin_20261125.py` 실행 완료 → 오프라인 계획·템플릿 검증(`PASS`) 및 관리자 CloudShell 스크립트 `runtime/paper_batch_v032_admin.py` 생성 완료.
    - 사용자 관리자 CloudShell 실행 완료: 1차 `RECONCILED_HALTED_PARENT_BATCH_FENCED` → `STACK_STATUS=UPDATE_COMPLETE` → `DEPLOYMENT_VERIFIED` → `REVIEW_ONLY`; 2차 `--arm`: `STACK_ALREADY_UPDATED` → `DEPLOYMENT_VERIFIED` → `BATCH_V032_ARMED; 15/15 verified; parent success required; no real orders`.
    - 작업 계정(`stock-paper-operator`) `paper_operations.py status --batch-plan runtime/paper-batch-plan-20261125-v032.json` 재조회: `ARMED`, `HALT/STOP` 없음, 지갑 `#200K-20261103` 가용 현금 `200,000원`, 중계 서버 `stopped`, 실행 작업 `0`.
- 변경 파일:
  - `stock-automation/src/stock_automation/config.py`
  - `stock-automation/src/stock_automation/indicators.py`
  - `stock-automation/src/stock_automation/engine.py`
  - `stock-automation/infra/paper_batch.py`
  - `stock-automation/infra/paper-five-session-batch.yaml`
  - `stock-automation/tests/test_indicators.py`
  - `stock-automation/tests/test_engine.py`
  - `stock-automation/tests/test_paper_batch.py`
  - `Codex_세션간_공동_인수인계.md`
  - `docs/운영 검증/공동_인수인계_세션기록_보관.md`
- 추가·변경 테스트:
  - `tests/test_indicators.py`: `test_incomplete_last_five_minute_bar_does_not_crush_volume_ratio_or_breakout_hold` 추가
  - `tests/test_engine.py`: `test_ma5_distance_up_to_11pct_and_consolidating_after_breakout_still_qualify` 추가
  - `tests/test_paper_batch.py`: `test_reconciled_halt_after_final_clean_report_is_accepted` 추가
- 전체 테스트 결과: `python -m unittest discover -s stock-automation/tests -v` → **586개 실행, 586개 통과 (`OK, skipped=2`)**, `compileall` 및 `git diff --check` 통과
- 수동 검증 결과: ECR 이미지 다운로드 해시 대조(42개 파일), 앱 스택 리비전 8 반영 확인, 관리자 CloudShell `BATCH_V032_ARMED` 및 `paper_operations.py status` 확인 완료
- 실패·미확인 사항: 없음
- 남은 위험: 없음 (`11/26` 오전 `09:45` `GATE`부터 새 5회 모의 batch 자동 시작)
- 실거래 상태: `비활성화 / 비상정지 ON / 실제 주문 없음`
- 다음 Codex의 첫 작업: `11/26` `09:45` `GATE` 및 `14:50~15:20` 첫 회차 실행 결과를 `paper_operations.py status --batch-plan runtime/paper-batch-plan-20261125-v032.json` 및 텔레그램 알림으로 확인한다.
- 사용자에게 확인받을 사항: 로컬 커밋들의 `origin/main` 푸시 여부
- 전달 파일 버전 또는 복사시각: `2026-11-25 19:40 KST`

### 2026-11-13 16:10 KST — PC-C → PC-C / PC-D

- 작업 PC alias: `PC-C`
- 작업 경로: `C:\Test`
- 요청 목표: `11/13` 오후 텔레그램 실패 알림 원인 규명, 키움 모의투자 시크릿 갱신 도구(`--update-kiwoom-demo`) 추가, 과거 24개 스냅샷 기반 계산식 전수 진단
- 완료한 작업:
  - **1. `11/13` 14:50 `SCAN_1450` 실패(`HALT`) 원인 규명**:
    - CloudWatch 로그(`/stock-automation/paper`) 및 DynamoDB `CONTROL#RUN#SCAN_1450` 확인 결과, `14:50:04.64` 시작 후 `0.66초` 만에 첫 키움 OAuth 토큰 요청에서 `InvalidCredentialsError` 발생 → 안전장치에 의해 `HALT: NEW_ENTRIES_HALTED` 기록 및 `15:10`·`15:20`·`15:50` 자동 차단(보유 포지션 0, 현금 `200,000원` 유지).
    - Secrets Manager 메타데이터(`DescribeSecret`, 비밀값 미조회) 확인 결과 `stock-automation-paper/kiwoom-demo-ow4CYm` 최초 등록일이 정확히 1개월 전인 `2026-10-13 22:47 KST`여서 만 30일(`11/12`) 경과 후 모의투자/앱키 만료로 인한 인증 거부임을 확인.
  - **2. 키움 모의 시크릿 단독 갱신 옵션(`--update-kiwoom-demo`) 추가**:
    - `stock-automation/tools/upload_paper_secrets.py`에 `--update-kiwoom-demo` 플래그 및 `update_kiwoom_demo()` 추가 (기존 ARN을 유지한 채 `stock-automation-paper/kiwoom-demo`에 새 `app_key_mock`/`app_secret_mock`만 `put_secret_value`로 숨김 입력 갱신).
    - `StrategyConfig`(`config.py`)에 `min_price: int = 1_000`을 명시하고 `aws_runtime.py`의 사전 가격 필터 상한을 `strategy_defaults.preferred_max_price`(`50,000`)로 연결.
  - **3. 전체 스냅샷(24개, 시세 914건) 기반 계산식 전수 진단 완료 (내일 구현 예정)**:
    - 하드 필터: `minimum_close_strength = 0.62`는 적정(`0.55`로 낮춰도 추가 통과 일반주 0건), `maximum_ma5_distance_pct = 8.0%`는 정배열 돌파주(`11/11 030530 원익홀딩스 +7.75%`)를 탈락시키므로 `11.0%` 수준 완화 필요.
    - 점수 계산식 왜곡 3건 확인: ① `five_min_volume_ratio`가 미완성 마지막 5분봉을 포함해 직전 50분 돌파 구간과 비교하여 오후 돌파 후 눌림 종목(`11/12 267850 아시아나IDT 59.16점`)에 `0점` 부여, ② `last_hour_return_pct`가 `+4.0%` 초과 시 즉시 `0점`으로 떨어지는 절벽 구조, ③ `breakout_holds`가 직전 100분 최고가를 요구해 전체 914건 중 `4.7%`만 `True`.
    - `origin/feature/closing-v0.4`의 `STOP_TOO_WIDE` ATR 하드 필터는 5만 원 이하 종목 235건 중 `58.3%`(137건)를 탈락시키므로 도입 제외, `v0.5`의 `FULL`/`CONDITIONAL` 등급 분리는 선별 검토.
- 변경 파일:
  - `stock-automation/src/stock_automation/config.py`
  - `stock-automation/src/stock_automation/aws_runtime.py`
  - `stock-automation/tools/upload_paper_secrets.py`
  - `stock-automation/tests/test_paper_secret_upload.py`
  - `Codex_세션간_공동_인수인계.md`
  - `docs/운영 검증/공동_인수인계_세션기록_보관.md`
- 추가·변경 테스트:
  - `tests/test_paper_secret_upload.py`: `test_update_kiwoom_demo_puts_secret_value_without_touching_other_secrets` 등 추가 (10개 통과)
- 전체 테스트 결과: `python -m unittest discover -s stock-automation/tests -v` → **583개 실행, 583개 통과 (`OK, skipped=2`)**, `compileall` 및 `git diff --check` 통과
- 수동 검증 결과: AWS CloudWatch/DynamoDB/SecretsManager 메타데이터 읽기 조사 완료
- 실패·미확인 사항: 사용자 키움 모의투자 재신청 및 `--update-kiwoom-demo` 실행 대기
- 남은 위험: 키움 모의투자 재신청 및 새 모의 App Key/Secret 갱신 전까지는 키움 모의 API 호출이 실패하므로, 시크릿 갱신 및 계산식 보완 후 새 batch를 무장해야 함.
- 실거래 상태: `비활성화 / 비상정지 ON / 실제 주문 없음`
- 다음 Codex의 첫 작업: 내일 세션에서 위 계산식 4가지 보완(`maximum_ma5_distance_pct`, `five_min_volume_ratio`, `last_hour_return_pct`, `breakout_holds`)을 구현·검증하고, 사용자 키움 모의키 갱신 확인 후 새 모의 이미지 및 batch를 준비한다.
- 사용자에게 확인받을 사항: 키움 모의투자 재신청 및 `upload_paper_secrets.py --update-kiwoom-demo` 완료 여부
- 전달 파일 버전 또는 복사시각: `2026-11-13 16:10 KST`

### 2026-11-13 14:36 KST — PC-C → PC-C / PC-D

- 작업 PC alias: `PC-C`
- 작업 경로: `C:\Test`
- 요청 목표: `closing-v0.3.1` 5회 모의 batch 중간 상태(`11/11`~`11/13` 오전) 점검 및 거래대금 상위(`ka10032`) 조회 단계에서 5만 원 이하·ETF 제외 사전 가격 필터링 구현
- 완료한 작업:
  - **1. AWS `closing-v0.3.1` 5회 모의 batch 상태 및 `11/11`·`11/12` 스냅샷 분석**:
    - `paper_operations.py status --batch-plan runtime/paper-batch-plan-20261110-v031.json` 조회 결과: 1회차(`11/11`→`11/12`) `REPORTED`(`NO_TRADE`), 2회차(`11/12`→`11/13`) `EXIT_0910: COMPLETED`·`REPORT_AM: REPORTED`(`NO_TRADE`), 3회차(`11/13`) `GATE: READY`, `HALT/STOP` 없음, 지갑 `#200K-20261103` 가용 현금 `200,000원`.
    - `11/11`·`11/12` 스냅샷 분석 결과: `ka10032` 상위 40개 슬롯 중 32개(80%)가 5만 원 초과 대형주여서 실제 1,000~50,000원 심사 대상이 하루 5~8종목에 불과했음을 확인(`11/12` `SHORTLIST_1510`에서는 8종목 중 `267850 아시아나IDT` 1종목이 하드 필터를 통과했으나 `15:20`에 최근 15분 `-7.40%` 급락으로 정상 보류됨).
  - **2. 거래대금 상위(`ka10032`) 가격 범위 사전 필터링 구현**:
    - `KiwoomSnapshotBuilder.build`(`kiwoom.py`)에 선택 인자 `min_price: int | None = None`, `max_price: int | None = None`을 추가하여 `candidate_codes is None`인 전체 스캔(`SCAN_1450`, `SHORTLIST_1510`) 시 `ka10032` 응답의 `cur_prc`가 `min_price ~ max_price`(`1,000 ~ 50,000원`) 안인 종목만 먼저 추린 뒤 `ranked[:candidate_limit]`(40개)를 자르도록 개선.
    - `aws_runtime.py`에서 `candidate_codes is None`일 때 `StrategyConfig`의 `min_price(1,000)`·`max_price(50,000)`를 전달하도록 연결(`ENTRY_1520`의 `shortlist.json` 재검증 시에는 `None`을 유지해 가격 변동 사유가 누락되지 않도록 보존).
    - 사용자 결정: 현재 진행 중인 `v0.3.1` 5회 모의 batch는 `11/18(수)` 오전까지 완주하고, 그 전까지 로컬에서 계산식·로직을 최대한 보완한 뒤 수요일(`11/18`)부터 새 이미지를 적용하기로 확정.
- 변경 파일:
  - `stock-automation/src/stock_automation/providers/kiwoom.py`
  - `stock-automation/src/stock_automation/aws_runtime.py`
  - `stock-automation/tests/test_kiwoom_provider.py`
  - `Codex_세션간_공동_인수인계.md`
  - `docs/운영 검증/공동_인수인계_세션기록_보관.md`
- 추가·변경 테스트:
  - `tests/test_kiwoom_provider.py`: `test_price_range_pre_filter_skips_out_of_range_rows_before_candidate_limit` 추가
- 전체 테스트 결과: `python -m unittest discover -s stock-automation/tests -v` → **582개 실행, 582개 통과 (`OK, skipped=2`)**, `compileall` 및 `git diff --check` 통과
- 수동 검증 결과: AWS `stock-paper-operator` 읽기 조회 및 `rejection_report.py` 스냅샷 분석 완료
- 실패·미확인 사항: 없음 (오늘 `11/13` 오후 `14:50~15:20` 3회차 실행 결과는 장 마감 후 확인 가능)
- 남은 위험: `11/18(수)` 새 batch 적용 전까지 AWS는 기존 `closing-v0.3.1` 이미지로 동작함(의도된 동작).
- 실거래 상태: `비활성화 / 비상정지 ON / 실제 주문 없음`
- 다음 Codex의 첫 작업: `11/13` 장 마감(`16:10` KST) 이후 3회차 스냅샷 결과 확인 및 `intraday_volume_profile.py` 실측 실행 등 `11/18(수)` 배포 전 계산식 보완 작업을 이어간다.
- 사용자에게 확인받을 사항: `origin/main` 푸시 시점 및 추가 계산식 보완 우선순위
- 전달 파일 버전 또는 복사시각: `2026-11-13 14:36 KST`

### 2026-11-12 21:00 KST — PC-C → PC-C / PC-D

- 작업 PC alias: `PC-C`
- 작업 경로: `C:\Test`
- 요청 목표: `docs/운영 검증/2026-11-12_계산식_검토후속_할일.md` 후속 작업 수행 (`v0.3.1` 마무리 확인, `closing-v0.3.2` 거래비용 반영 수량 계산 및 갭 손실 표시, 시간대별 거래량 배율 검증 도구 구현, 60점 기준 검증 준비 확인, 설계 문서 2종 작성)
- 완료한 작업:
  - **1. `v0.3.1` 마무리 확인**: 챔피언 설정 로더(`learning.load_champion_strategy_config`)에 `code_rule_version` 비교(`champion_matches_code`)를 추가해 이전 규칙 버전에서 튜닝된 챔피언이 새 코드의 기본값을 덮어쓰지 않도록 보호(S3 객체 삭제 없음). `origin/feature/closing-v0.4`(`94b8a57`, `c160fc6`)와의 중복 파일(`config.py`, `risk.py`, `engine.py`, `models.py`, `reporting.py`, `learning.py`, `aws_runtime.py`) 확인 및 무병합 유지.
  - **2. `closing-v0.3.2` 거래비용 반영 및 갭 손실 표시 (작업 A)**:
    - `StrategyConfig.rule_version`을 `"closing-v0.3.2"`로 올리고 `buy_fee_bps=1.5`, `sell_fee_bps=1.5`, `sell_tax_bps=20.0`(`sell_cost_bps=21.5`)을 추가.
    - `risk.build_position_plan`에 선택 인자 `buy_cost_bps=0.0, sell_cost_bps=0.0`을 추가해 기본 호출(`day_trade.py` 등)은 기존 동작을 그대로 유지하고, 종가배팅(`engine.py`)과 리플레이(`backtest.py`), AWS 런타임(`aws_runtime.py`)은 왕복 비용(주당 올림)을 손절폭에 더해 `risk_amount <= 3,300원`을 지키도록 구현.
    - 시가 갭 하락(`-5%`, `-10%`) 시 총 예상 손실(`gap_loss_5pct`, `gap_loss_10pct`, 비용 포함)을 `PositionPlan`, `Position`, `Decision`(`to_dict()`), 마크다운 보고서(`reporting.write_markdown_report`)에 추가.
    - 가격대별(`5,000` / `10,000` / `30,000` / `50,000`원) 수량 변화와 `-3%` / `-5%` / `-7%` / `-10%` 갭 손실 시나리오 표를 `docs/프로그램 설계/2026-11-12_종가배팅_비용반영_수량_및_갭손실_시나리오.md`에 작성.
  - **3. 거래량 배율 시간대 보정 검증 도구 (작업 B)**:
    - 읽기 전용 분석 도구 `stock-automation/tools/intraday_volume_profile.py` 구현 (`14:50`, `15:00`, `15:10`, `15:20` 누적 거래량 비율 및 `15:20~15:30` 장마감 단일가 비중 계산, `390분` vs `380분` 선형 기준 비교, 평일 `14:40~15:30` KST 실행 차단).
  - **4. 60점 기준 검증 준비 확인 (작업 C)**:
    - `aws_runtime.py`가 `ENTRY_1520` 스냅샷·판단 JSON에 상위 30개 후보의 점수·탈락 사유를 모두 저장하고 있음을 확인하고, 미매수 통과 후보(`60~69` vs `70+`)의 익일 `09:10` 가상 손익 비교 설계를 `docs/프로그램 설계/2026-11-12_거래량배율_시간대보정_및_60점기준_검토.md`에 정리.
- 변경 파일:
  - `stock-automation/src/stock_automation/config.py`
  - `stock-automation/src/stock_automation/risk.py`
  - `stock-automation/src/stock_automation/models.py`
  - `stock-automation/src/stock_automation/engine.py`
  - `stock-automation/src/stock_automation/reporting.py`
  - `stock-automation/src/stock_automation/learning.py`
  - `stock-automation/src/stock_automation/aws_runtime.py`
  - `stock-automation/src/stock_automation/backtest.py`
  - `stock-automation/README.md`
  - `stock-automation/tools/intraday_volume_profile.py`
  - `stock-automation/tests/test_engine.py`
  - `stock-automation/tests/test_reporting.py`
  - `stock-automation/tests/test_champion_config.py`
  - `stock-automation/tests/test_intraday_volume_profile.py`
  - `docs/프로그램 설계/2026-11-12_종가배팅_비용반영_수량_및_갭손실_시나리오.md`
  - `docs/프로그램 설계/2026-11-12_거래량배율_시간대보정_및_60점기준_검토.md`
  - `Codex_세션간_공동_인수인계.md`
  - `docs/운영 검증/공동_인수인계_세션기록_보관.md`
- 추가·변경 테스트:
  - `tests/test_engine.py`: 거래비용 반영 수량 축소(`10,000원` 진입 시 `11주 → 10주`), `gap_loss_5pct`/`gap_loss_10pct` 기록 검증 추가
  - `tests/test_reporting.py`: 마크다운 보고서 시가 갭 손실(`-5%` / `-10%`) 출력 검증 추가
  - `tests/test_champion_config.py`: `base_rule_version` 불일치 챔피언 무시 검증 추가
  - `tests/test_intraday_volume_profile.py`: 시간대별 누적 거래량 비율·단일가 비중 계산 및 `14:40~15:30` 실행 차단 단위 테스트 추가
- 전체 테스트 결과: `python -m unittest discover -s stock-automation/tests -v` → **581개 실행, 581개 통과 (`OK, skipped=2`)**, `compileall` 및 `git diff --check` 통과
- 수동 검증 결과: 오프라인 픽스처 및 단위 테스트로 검증 완료
- 실패·미확인 사항:
  - 로컬 AWS CLI `stock-paper-operator` 세션 만료(`LoginRefreshRequired`)로 현재 진행 중인 `v0.3.1` 5회 모의 batch(`11/11~11/18`) 실시간 상태 조회는 사용자 `aws login --profile stock-paper-operator --remote` 갱신 후 확인 가능 (AWS 내부 예약 실행 자체는 IAM 역할로 정상 작동하며 PC 로그인과 무관).
  - 진행 중인 `v0.3.1` 모의 batch 기록 리셋을 막기 위해 `closing-v0.3.2`는 로컬 코드·테스트에만 반영하고 AWS 이미지는 교체하지 않음.
- 남은 위험:
  - `origin/feature/closing-v0.4` 브랜치와 `config.py`, `risk.py`, `engine.py`, `models.py`, `reporting.py`, `learning.py`, `aws_runtime.py`가 겹치므로 향후 `v0.4` 도입 시 자동 병합 대신 `v0.3.2` 위에 필요한 변경만 선별 이식해야 함.
- 실거래 상태: `비활성화 / 비상정지 ON / 실제 주문 없음`
- 다음 Codex의 첫 작업: `11/18` `closing-v0.3.1` 5회 모의 batch 종료 후 결과를 집계하고, 축적된 스냅샷으로 `intraday_volume_profile.py` 및 60~69점 대조군 분석을 실행한 뒤 사용자 승인 하에 `closing-v0.3.2` AWS 모의 이미지를 배포한다.
- 사용자에게 확인받을 사항: 이번 변경분(`v0.3.1` 미커밋 코드 포함 + `v0.3.2` + 후속 도구·문서)의 Git 커밋 및 `origin/main` 푸시 여부
- 전달 파일 버전 또는 복사시각: `2026-11-12 21:00 KST`

### 2026-11-10 22:30 KST PC-C / Claude → PC-C / closing-v0.3.1 5회 모의 batch ARMED(11/11 진입부터)

- 사용자 관리자 CloudShell `paper_batch_v031_admin.py`: 1차 `FINISHED_PARENT_BATCH_FENCED` → `STACK_STATUS=UPDATE_COMPLETE` → `DEPLOYMENT_VERIFIED` → `REVIEW_ONLY`. 2차 `--arm`: `STACK_ALREADY_UPDATED` → `DEPLOYMENT_VERIFIED` → `BATCH_V031_ARMED; 15/15 verified; parent success required; no real orders`.
- 작업 계정 재조회(읽기만): 새 batch ARMED, HALT/STOP 없음, 5회 모두 NO_RECORD(진입 전 정상), 지갑 `#200K-20261103` 200000, 서버 stopped, 작업 0. 로컬 계획 `runtime/paper-batch-plan-20261110-v031.json` status를 `ARMED_IN_AWS`로 표시(Git 제외).
- 주의: `tools/paper_operations.py`의 기본 `--batch-plan`은 여전히 11/02 계획이다. 새 batch는 `--batch-plan runtime/paper-batch-plan-20261110-v031.json`으로 조회한다(기본값 변경은 코드 변경이라 미반영). stop은 작업 계정 S3 쓰기 권한이 없어 관리자 필요(이전과 같음).
- 다음: 11/11 09:25 GATE·14:50~15:20 첫 판단 결과 확인(텔레그램·status). 거래량 효과는 새 스냅샷의 탈락 사유 집계로 확인. 종가 강도 0.55는 결과 후 사용자 결정.
- 실거래 상태: 변경 없음. 비상정지 ON, 주문 가능 작업 정의 없음. 이 batch는 모의 원장만 기록.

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
