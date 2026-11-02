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

### 2026-11-02 11:50 KST — PC-C / Claude → PC-C·PC-D / 현재 v3 운용 stop 완료, 20만 원 전환 추가 승인

- 시작: `main` / `96f70bb`(= `origin/main`), 작업 트리 clean. 필수 3문서는 10/29 기록 포함 확인.
- **발견:** `tools/paper_operations.py`는 v2 batch(`runtime/paper-batch-plan-20261022-reviewed4.json`, `stack_name` `stock-automation-paper-batch-v2` 고정)만 다룬다. 실제 운용은 관리자가 만든 **v3**(`runtime/paper-batch-plan-20261026-followon.json`, 10/27~11/02 진입)다. 기본 `status`는 10/23 pilot만 보였고(`follow_on: ADMIN_CREATION_PENDING`), `stop`을 그대로 실행하면 v3에 STOP이 저장되지 않는다. 작업지시서 2-3의 stop 명령은 v3에 맞지 않았다(10/28 PC-C 검토에서 놓침).
- v3 상태(작업 계정 S3 읽기만): `ARMED`, HALT·STOP 없음, 1~4회차 GATE/START_PM `READY`·ENTRY_1520/EXIT_0910 `COMPLETED`·REPORT_AM `REPORTED`, 5회차(11/02) GATE `READY`만. 작업지시서 2-3 조건 충족.
- 배포된 v3 batch 코드(템플릿 내장 소스) 확인: 루트 `STOP.json`이 있으면 `START_PM` 포함 모든 진입 단계가 `BATCH_MANUALLY_STOPPED`로 차단되고 HALT(reason 동일)를 남긴다. 새 `stopped_batch_session` DEPLOYMENT_CHECK가 허용하는 형태.
- stop: 저장소 `BatchOperations.stop_entries`를 v3 계획으로 호출 → 작업 계정 `s3:PutObject` **AccessDenied**(변경 없음). 사용자가 **관리자 CloudShell**에서 `STOP.json`(`STOPPED_BY_OPERATOR`, `at` 2026-11-02T02:38:14Z, `--if-none-match '*'`) 저장. 명령 원문은 Git 제외 `runtime/stop-v3-cloudshell-20261102.txt`. 작업 계정으로 재조회해 `STOP: STOPPED_BY_OPERATOR` 확인. 진입 예약 9개는 끄지 않았다(14:40부터 차단 기록·텔레그램 `BLOCKED_OR_FAILED` 알림 예상, 서버 기동·매수 없음).
- 사용자 추가 승인(11/02, "3가지 승인"): ① 앱 스택 `StartingCash` 등 200000·`PaperWalletEpoch=200K-20261103` ② 웹 대시보드 스택 같은 `PaperWalletEpoch` ③ 새 batch 계획 `starting_cash "200000"`·`wallet_epoch`. 10/28 사전 승인 4개와 합쳐 이번 전환 범위.
- 일정: 사용자 결정으로 오늘 배포, 첫 진입 11/03 목표. `stopped_batch_session`은 첫 진입일을 뒤로 미룰 수 있으므로 막히면 날짜만 바꾼 새 계획으로 다시 준비한다.
- 변경 파일: 이 문서. 코드 변경 없음. 실거래 상태: 변경 없음, 실제 주문 없음.

### 2026-10-29 16:05 KST — PC-D / Claude → PC-C / 모의 원금 20만 원 전환 구현(main `86c9ffd`·`f322eb6`, 브랜치 `834516d`·`de6a215`)

- 요청: `docs/프로그램 설계/2026-10-29_모의원금_20만원_전환명세.md` 구현. main 먼저 커밋 후 `feature/closing-v0.4`(`c160fc6` 위, `D:/Test-logic-v04`)에 cherry-pick. AWS 배포·스택 변경 금지.
- 시작 상태: main 작업 트리에 이 명세의 **미완성 구현이 미커밋으로 이미 있었다**(`paper_wallet.py`·`aws_runtime.py`·`config.py` 등 14개, 작성 세션 기록 없음). 삭제하지 않고 검토해 이어서 완성했다. 당시 빠진 것: 테스트 갱신(배치 `wallet(plan)` 오류 2, 백테스트 기대값 2), JSON 템플릿 3개 재생성, 배치 상태의 epoch 지갑, 대시보드 Lambda epoch, 명세 테스트.
- 구현(main):
  - 시작 금액 기본값 200000: `aws_runtime.py`(STARTING_CASH 2곳·MEDIUM·DAY_TRADE), `infra/cloudformation.yaml`, 빌더로 재생성한 `paper-worker-verification.yaml`·`paper-one-session-pilot.yaml`·`paper-five-session-batch.yaml`(스크래치에 생성 → diff 검토 → 반영, 저장본 = 빌더 출력 확인).
  - 손실 한도: `StrategyConfig.max_daily_loss` 3,300, `DayTradeConfig.maximum_position_loss` 2,700, `MediumTermConfig.maximum_position_loss` 6,700. `learning.py`는 이 값을 조정하지 않음(점수·종가강도·거래량·상승률·MA5 거리만). 배분 비율·하드 필터·점수식·`rule_version`·`LIVE_*` 변경 없음.
  - `src/stock_automation/paper_wallet.py`(신규, 표준 라이브러리만): `wallet_key()` 하나로 모든 지갑 키 생성, `PAPER_WALLET_EPOCH`가 있으면 `#<epoch>`(1~40자 영숫자·`_`·`-`, 그 외 ValueError). 진입·청산·중기·단타·`tools/paper_operations.py`가 이 함수를 쓴다.
  - 포지션(`OPEN#CLOSING_BET#*`, `OPEN#MEDIUM_TERM`, `OPEN#DAY_TRADE`)에 `wallet_key` 저장, 청산은 저장된 키로. 키 없는 기존 포지션은 epoch 없는 옛 키.
  - `is_current_wallet()`: 대시보드·15:50 총자산은 현재 epoch의 모의 지갑만 합산. 모의 전략 키가 아닌 `WALLET#LIVE…`·`WALLET#TEST` 등은 숨기지 않음.
  - `PaperWalletEpoch` 파라미터(기본 빈 값, `[A-Za-z0-9_-]{0,40}`) → 컨테이너 `PAPER_WALLET_EPOCH`: 앱·worker·pilot·batch 템플릿. **명세 외 추가:** `paper-web-dashboard.yaml`(빌더 `build_web_dashboard_template.py`)의 Lambda 환경변수에도 추가하고 `package_web_dashboard.py`가 `paper_wallet.py`를 포함. 이게 없으면 웹 대시보드가 60만·20만 지갑을 합산한다.
  - `infra/paper_pilot.py`·`paper_batch.py`(미완성 구현에 있던 것 유지·검토): 승인 자본을 `600000`/epoch 없음, `200000`/epoch 필수 두 쌍만 허용. 배치 지갑 검사는 epoch가 있으면 그 epoch 지갑만 본다(옛 지갑은 이력으로 둠). 20만 원 배치 계획에는 `starting_cash: "200000"`과 `wallet_epoch`가 필요하다.
  - `tools/paper_operations.py`: 파일럿·배치 `status`가 계획 `parameters.PaperWalletEpoch`의 지갑을 읽고 `wallet_key`를 출력(읽기만).
  - 대시보드 안전 표시 "일손실 한도" 10,000원 → 3,300원(`f322eb6`). `README.md` 한도·epoch 설명 갱신.
- 테스트(명세 7개 대응): 1 `test_aws_runtime.test_wallet_epoch_creates_new_200k_wallet_and_keeps_the_old_one`, 2 `test_paper_wallet.test_without_epoch_every_key_is_the_original_one`, 3 `test_aws_runtime.test_exit_returns_cash_to_the_wallet_that_paid_for_the_entry`(종가·중기, 청산 시점 epoch가 달라도 저장 키 사용), 4 `test_paper_wallet.test_closing_bet_with_200k`(+브랜치 `test_conditional_closing_bet_with_200k`: 손실 ≤ 1,650·투자 ≤ 40,000), 5 `test_day_trade_and_medium_term_with_200k`, 6 `test_dashboard.test_wallet_epoch_shows_only_the_current_paper_wallets`·`test_paper_operations.test_status_reads_the_wallet_of_the_stack_epoch`, 7 `test_paper_wallet.test_starting_cash_defaults_are_200k_and_epoch_is_passed_to_the_worker`. 추가: epoch 형식·비모의 키, 한도 상수, 총자산 epoch 합산, 배치 20만 자본 쌍·epoch 지갑 검사, aws_runtime 기본값.
- **기대값 변경:** main `test_backtest` 2건(순손익 7,500→1,900, −11,000→−3,000; 3,300원 한도로 3주). `test_paper_batch` 2건은 `wallet()` → `wallet(plan)` 호출만. 브랜치 `test_engine` 5건: v0.4 큰 ATR 수량 8→2·한도 3,300, v0.5 FULL `max_loss` 10,000→3,300·수량 11→3, CONDITIONAL 5,000→1,650(2건, notes 문구 포함), CONDITIONAL 0주 사례는 148,000원·현금 60만 → 50,000원·현금 20만(정식 3,300원으로는 148,000원 종목이 0주가 되어 원래 의도 유지 불가). 브랜치 README 등급 표 한도 3,300/1,650원.
- 브랜치 cherry-pick 충돌 1곳: `aws_runtime._run_worker`의 champion 처리. 브랜치의 `champion_matches_code` 검사를 유지하고 지갑 키만 `paper_wallet_key`로 해결.
- 전체 테스트(PC-D 이번 실행, `stock-automation`, `PYTHONPATH=src`, `unittest discover -s tests`): main **433개, 실패 2·오류 7·skip 2**, 브랜치 **468개, 실패 2·오류 7·skip 2**. 9건 모두 `boto3`/`botocore`/`truststore` 없음(HEAD 기준선과 같은 9건, 새 실패 0). 양쪽 `compileall -q src tests tools infra` 통과, `git diff --check` 통과.
- 미실행: PC-C 전체 테스트(boto3 계열 `test_worker_verifier`·`test_paper_control`·`test_runtime_safety`·`test_scheduled_execution`). `tools/validate_paper_infrastructure.py`(PC-D에 `cfnlint` 없음). worker 템플릿 일치는 `test_worker_verifier` 대신 빌더 출력과 직접 비교로 확인.
- 남은 위험: 전환 시 열린 옛 포지션이 있으면 15:50 총자산은 옛 지갑 현금을 빼고 그 포지션 평가액은 더한다(명세대로 열린 포지션 0에서 전환). 웹 대시보드 스택에도 같은 `PaperWalletEpoch`를 넣어야 한다. 대화 추천 규칙(`AGENTS.md` 12절 일손실 약 10,000원)은 바꾸지 않음.
- 실거래 상태: 변경 없음. `LIVE_*`·비상정지·실계좌 Secret·실제 주문 없음. AWS 호출·배포·스택 변경·이미지 빌드 없음. push 안 함(사용자가 직접).
- 다음: PC-C에서 main·브랜치 전체 테스트(boto3 포함)와 `validate_paper_infrastructure.py`. 11/03 전 사용자 승인 후 이미지 빌드, 앱·배치·웹 스택에 `StartingCash` 등 200000·`PaperWalletEpoch=200K-20261103`, 배치 계획 `starting_cash "200000"`·`wallet_epoch`. 반영 전 열린 모의 포지션 0 확인.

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
