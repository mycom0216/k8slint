# K8sLint

쿠버네티스 매니페스트 점검기. **외부 라이브러리 없이**(PyYAML 미사용) 직접 만든 YAML 부분집합 파서로 읽고, 위험한 설정을 규칙으로 판정한다. 지원하지 않는 구문은 조용히 넘기지 않고 경고(KL900)로 알린다.

## 실행
```bash
cd k8slint
set PYTHONPATH=src            # PowerShell: $env:PYTHONPATH="src"
python -m k8slint check samples/set2_risky
python -m k8slint check samples/set3_mixed --format json --fail-on high
python -I -m unittest discover -s tests
```
`PATH`는 파일 또는 디렉터리(`.yaml` `.yml` `.json`)이고 여러 개를 줄 수 있다.
종료코드: 0 정상, 1 `--fail-on` 기준 이상 지적, 2 입력 오류.

## 규칙
| ID | 심각도 | 내용 |
|---|---|---|
| KL001 / KL002 | MEDIUM / LOW | resources.limits / requests 없음 |
| KL003 | MEDIUM | latest 또는 태그 없는 이미지 |
| KL004 / KL005 | MEDIUM / HIGH | runAsNonRoot 미보장 / privileged |
| KL006 / KL007 | LOW | readinessProbe / livenessProbe 없음 |
| KL008 | LOW | replicas 1 (미지정 포함) |
| KL009 / KL010 | HIGH | hostNetwork / hostPath |
| KL011 | MEDIUM | Service 셀렉터와 맞는 워크로드 없음 (교차 문서 검사) |
| KL012 | HIGH | 비밀로 보이는 환경변수의 평문 값 (값은 출력하지 않음) |
| KL900 / KL901 | INFO / HIGH | 파서 경고 / 문서 해석 실패 |

## 구조
```
src/k8slint/   yamlmini(파서) · rules · mask · model · report · cli
samples/       set1_clean · set2_risky · set3_mixed (모두 가짜 데이터)
tests/         unittest 54개
docs/          요구사항 분석서·명세서, 개발일정표, 포트폴리오, 순서도, 데이터정의서
```

## 파서 한계 (요약)
앵커·별칭·태그·플로우 스타일(`["a"]`)은 해석하지 못하고 경고 후 원문 문자열로 둔다. 탭 들여쓰기·중복 키·여러 줄 일반 스칼라는 해당 문서를 오류(KL901)로 건너뛴다. 지적에는 줄 번호 대신 리소스 종류·이름·필드 경로가 나온다. 자세한 내용은 [포트폴리오](docs/04_포트폴리오.md)의 한계 절과 [데이터정의서](docs/06_데이터정의서.md)를 참고.

## 문서
- [01 요구사항 분석서](docs/01_요구사항분석서.md)
- [02 요구사항 명세서](docs/02_요구사항명세서.md)
- [03 개발 일정표](docs/03_개발일정표.md)
- [04 포트폴리오](docs/04_포트폴리오.md)
- [05 순서도](docs/05_순서도.md)
- [06 데이터정의서](docs/06_데이터정의서.md)
