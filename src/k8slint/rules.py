"""점검 규칙. 입력은 파싱된 문서 목록이고, 교차 문서 검사(KL011)는 입력 전체를 한 번에 본다."""
from __future__ import annotations

from .mask import is_secret_env_name
from .model import Finding

RULES = {
    "KL001": ("MEDIUM", "resources.limits 없음"),
    "KL002": ("LOW", "resources.requests 없음"),
    "KL003": ("MEDIUM", "latest 또는 태그 없는 이미지"),
    "KL004": ("MEDIUM", "runAsNonRoot가 true가 아님"),
    "KL005": ("HIGH", "privileged 컨테이너"),
    "KL006": ("LOW", "readinessProbe 없음"),
    "KL007": ("LOW", "livenessProbe 없음"),
    "KL008": ("LOW", "replicas 1 (미지정 포함)"),
    "KL009": ("HIGH", "hostNetwork 사용"),
    "KL010": ("HIGH", "hostPath 볼륨 사용"),
    "KL011": ("MEDIUM", "Service 셀렉터와 일치하는 워크로드 없음"),
    "KL012": ("HIGH", "비밀로 보이는 환경변수가 평문 값"),
    "KL900": ("INFO", "파서 경고(미지원 구문)"),
    "KL901": ("HIGH", "문서 해석 실패"),
}

WORKLOAD_KINDS = {
    "Pod", "Deployment", "StatefulSet", "DaemonSet", "ReplicaSet",
    "ReplicationController", "Job", "CronJob",
}
NO_PROBE_KINDS = {"Job", "CronJob"}
REPLICA_KINDS = {"Deployment", "StatefulSet"}


def _get(d, *keys):
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


def _dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _list(v) -> list:
    return v if isinstance(v, list) else []


# 리소스 종류에 따라 PodSpec 위치가 다르다. 공통 검사에 넘길 스펙과 라벨뿐 아니라 보고서에 쓸 원래 경로까지 돌려준다.
def _pod_parts(kind: str, d: dict):
    if kind == "Pod":
        return _dict(d.get("spec")), _dict(_get(d, "metadata", "labels")), "spec"
    if kind == "CronJob":
        tmpl = _get(d, "spec", "jobTemplate", "spec", "template")
        base = "spec.jobTemplate.spec.template.spec"
    else:
        tmpl = _get(d, "spec", "template")
        base = "spec.template.spec"
    if not isinstance(tmpl, dict):
        return None
    return _dict(tmpl.get("spec")), _dict(_get(tmpl, "metadata", "labels")), base


class _Ctx:
    def __init__(self, file, document, kind, name, namespace):
        self.file, self.document = file, document
        self.kind, self.name, self.namespace = kind, name, namespace

    def make(self, rule, message, path, container=None) -> Finding:
        return Finding(rule, RULES[rule][0], message, self.file, self.document,
                       self.kind, self.name, self.namespace, path, container)


def _image_tag_problem(image: str) -> bool:
    """latest이거나 태그가 없으면 True. 다이제스트(@sha256:..)로 고정되어 있으면 False."""
    if "@" in image:
        return False
    last = image.rsplit("/", 1)[-1]
    if ":" not in last:
        return True
    return last.rsplit(":", 1)[1] == "latest"


def _check_workload(ctx: _Ctx, d: dict, podspec: dict, base: str) -> list:
    out: list = []
    podsec = _dict(podspec.get("securityContext"))

    if podspec.get("hostNetwork") is True:
        out.append(ctx.make("KL009", "파드가 hostNetwork: true 로 호스트 네트워크를 사용합니다", f"{base}.hostNetwork"))
    for i, vol in enumerate(_list(podspec.get("volumes"))):
        if isinstance(vol, dict) and "hostPath" in vol:
            hp = vol.get("hostPath")
            host = hp.get("path") if isinstance(hp, dict) else None
            out.append(ctx.make(
                "KL010", f"볼륨 '{vol.get('name')}'이 호스트 경로({host})를 직접 마운트합니다", f"{base}.volumes[{i}]"))

    if ctx.kind in REPLICA_KINDS:
        replicas = _get(d, "spec", "replicas")
        if replicas is None:
            out.append(ctx.make("KL008", "replicas가 지정되지 않아 기본값 1로 동작합니다", "spec.replicas"))
        elif isinstance(replicas, int) and not isinstance(replicas, bool) and replicas == 1:
            out.append(ctx.make("KL008", "replicas가 1이라 단일 장애점입니다", "spec.replicas"))

    for section, is_init in (("containers", False), ("initContainers", True)):
        for idx, c in enumerate(_list(podspec.get(section))):
            if not isinstance(c, dict):
                continue
            cname = str(c.get("name")) if c.get("name") is not None else f"#{idx}"
            path = f"{base}.{section}[{idx}]"
            res = _dict(c.get("resources"))
            if not _dict(res.get("limits")):
                out.append(ctx.make("KL001", f"컨테이너 '{cname}'에 resources.limits가 없습니다", f"{path}.resources", cname))
            if not _dict(res.get("requests")):
                out.append(ctx.make("KL002", f"컨테이너 '{cname}'에 resources.requests가 없습니다", f"{path}.resources", cname))

            image = c.get("image")
            if isinstance(image, str) and _image_tag_problem(image):
                out.append(ctx.make("KL003", f"컨테이너 '{cname}'의 이미지 '{image}'가 latest이거나 태그가 없습니다", f"{path}.image", cname))

            sc = _dict(c.get("securityContext"))
            # 컨테이너의 명시 설정이 파드 기본값보다 우선한다. 둘 다 없다면 양수 사용자 ID인지 확인한다.
            if "runAsNonRoot" in sc:
                nonroot = sc["runAsNonRoot"] is True
            elif "runAsNonRoot" in podsec:
                nonroot = podsec["runAsNonRoot"] is True
            else:
                uid = sc.get("runAsUser", podsec.get("runAsUser"))
                nonroot = isinstance(uid, int) and not isinstance(uid, bool) and uid > 0
            if not nonroot:
                out.append(ctx.make("KL004", f"컨테이너 '{cname}'의 runAsNonRoot가 true로 보장되지 않습니다", f"{path}.securityContext", cname))
            if sc.get("privileged") is True:
                out.append(ctx.make("KL005", f"컨테이너 '{cname}'가 privileged: true 입니다", f"{path}.securityContext.privileged", cname))

            # 한 번 실행되고 종료되는 init 컨테이너와 Job 계열에는 장기 실행 컨테이너용 프로브 점검을 적용하지 않는다.
            if not is_init and ctx.kind not in NO_PROBE_KINDS:
                if not c.get("readinessProbe"):
                    out.append(ctx.make("KL006", f"컨테이너 '{cname}'에 readinessProbe가 없습니다", path, cname))
                if not c.get("livenessProbe"):
                    out.append(ctx.make("KL007", f"컨테이너 '{cname}'에 livenessProbe가 없습니다", path, cname))

            for ei, env in enumerate(_list(c.get("env"))):
                if not isinstance(env, dict) or "valueFrom" in env:
                    continue
                value = env.get("value")
                # 비밀로 보이는 환경 변수는 설정 여부만 지적한다. 값 자체를 출력하지 않아 점검 리포트에서 비밀이 복사되지 않는다.
                if is_secret_env_name(env.get("name")) and value not in (None, ""):
                    out.append(ctx.make(
                        "KL012",
                        f"환경변수 '{env.get('name')}'에 비밀로 보이는 값이 평문으로 지정되어 있습니다 (값은 마스킹됨)",
                        f"{path}.env[{ei}]", cname))
    return out


def _selector_text(sel: dict) -> str:
    return ",".join(f"{k}={v}" for k, v in sorted(sel.items(), key=lambda kv: str(kv[0])))


def _check_services(services: list, workloads: list) -> list:
    out: list = []
    for ctx, sel in services:
        if not sel:
            continue
        same_ns = [labels for ns, labels in workloads if ns == ctx.namespace]
        if not same_ns:
            continue  # 같은 네임스페이스의 워크로드가 입력에 없으면 검증할 수 없다
        # Service는 selector의 모든 키/값과 일치하는 파드가 하나라도 있으면 연결할 수 있다. 다른 네임스페이스는 비교 대상이 아니다.
        matched = any(all(k in labels and str(labels[k]) == str(v) for k, v in sel.items()) for labels in same_ns)
        if not matched:
            out.append(ctx.make(
                "KL011",
                f"Service '{ctx.name}'의 selector({_selector_text(sel)})와 일치하는 파드 템플릿 라벨이 같은 네임스페이스에 없습니다",
                "spec.selector"))
    return out


def analyze(entries: list) -> list:
    """entries: [(파일 경로, Doc), ...] 전체를 보고 지적 목록을 만든다."""
    findings: list = []
    workloads: list = []
    services: list = []
    for file, doc in entries:
        d = doc.data
        if not isinstance(d, dict) or not isinstance(d.get("kind"), str):
            continue
        kind = d["kind"]
        meta = _dict(d.get("metadata"))
        name = str(meta["name"]) if meta.get("name") is not None else None
        namespace = str(meta.get("namespace") or "default")
        ctx = _Ctx(file, doc.index, kind, name, namespace)
        if kind in WORKLOAD_KINDS:
            parts = _pod_parts(kind, d)
            if parts is None:
                continue
            podspec, labels, base = parts
            workloads.append((namespace, labels))
            findings.extend(_check_workload(ctx, d, podspec, base))
        elif kind == "Service":
            services.append((ctx, _dict(_get(d, "spec", "selector"))))
    findings.extend(_check_services(services, workloads))
    return findings


def issue_finding(rule: str, file: str, document: int, line, message: str) -> Finding:
    where = f" (줄 {line})" if line else ""
    return Finding(rule, RULES[rule][0], f"{message}{where}", file, document, None, None, None, None, None)
