import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from k8slint.cli import collect_files, main  # noqa: E402
from k8slint.rules import RULES, analyze  # noqa: E402
from k8slint.yamlmini import parse_json_stream, parse_yaml_stream  # noqa: E402

SAMPLES = ROOT / "samples"


def parse_ok(text):
    r = parse_yaml_stream(text)
    assert not r.errors, r.errors
    return r


def data(text):
    return parse_ok(text).docs[0].data


def lint(text, file="t.yaml"):
    r = parse_yaml_stream(text)
    assert not r.errors, r.errors
    return analyze([(file, d) for d in r.docs])


def rules_of(findings):
    return sorted(f.rule for f in findings)


def deploy(kind="Deployment", replicas=2, image="app:1.0", resources=True, probes=True,
           container_extra="", pod_extra="", labels="app: a"):
    lines = ["apiVersion: apps/v1", f"kind: {kind}", "metadata:", "  name: a"]
    lines += ["spec:"]
    if replicas is not None and kind in ("Deployment", "StatefulSet"):
        lines += [f"  replicas: {replicas}"]
    lines += ["  template:", "    metadata:", "      labels:", f"        {labels}", "    spec:",
              "      securityContext:", "        runAsNonRoot: true"]
    if pod_extra:
        lines += ["      " + x for x in pod_extra.splitlines()]
    lines += ["      containers:", "        - name: c", f"          image: {image}"]
    if resources:
        lines += ["          resources:", "            requests:", "              cpu: 1m",
                  "            limits:", "              cpu: 2m"]
    if probes:
        lines += ["          readinessProbe:", "            exec:", "              command: [] ",
                  "          livenessProbe:", "            exec:", "              command: [] "]
    if container_extra:
        lines += ["          " + x for x in container_extra.splitlines()]
    return "\n".join(lines) + "\n"


class ParserTest(unittest.TestCase):
    def test_nested_map_and_list(self):
        d = data("a:\n  b: 1\n  c:\n    - x\n    - y: 2\n      z: three\n    - \"q: r\"\nd: true\n")
        self.assertEqual(d, {"a": {"b": 1, "c": ["x", {"y": 2, "z": "three"}, "q: r"]}, "d": True})

    def test_list_at_same_indent_as_key(self):
        self.assertEqual(data("args:\n- a\n- b\nimage: x\n"), {"args": ["a", "b"], "image": "x"})

    def test_four_space_indent_and_nested_items(self):
        d = data("a:\n    b:\n        - n: 1\n          m: 2\n        - n: 3\n")
        self.assertEqual(d, {"a": {"b": [{"n": 1, "m": 2}, {"n": 3}]}})

    def test_comments_and_quotes(self):
        d = data('key: "a # b"  # real comment\nk2: it\'s fine # c\nk3: \'x # y\'\n# only comment\n')
        self.assertEqual(d, {"key": "a # b", "k2": "it's fine", "k3": "x # y"})

    def test_colons_in_values(self):
        d = data("image: nginx:1.25\nurl: http://x:80/p\n")
        self.assertEqual(d, {"image": "nginx:1.25", "url": "http://x:80/p"})

    def test_scalar_types(self):
        d = data("a: 007\nb: 1.5\nc: -3\nd: yes\ne: null\nf: ~\ng:\nh: False\ni: '5'\n")
        self.assertEqual(d, {"a": "007", "b": 1.5, "c": -3, "d": "yes", "e": None, "f": None,
                             "g": None, "h": False, "i": "5"})

    def test_empty_flow_has_no_warning(self):
        r = parse_ok("a: []\nb: {}\n")
        self.assertEqual(r.docs[0].data, {"a": [], "b": {}})
        self.assertEqual(r.warnings, [])

    def test_flow_style_warns_and_keeps_raw(self):
        r = parse_ok('args: ["--a", "--b"]\n')
        self.assertEqual(len(r.warnings), 1)
        self.assertEqual(r.warnings[0].line, 1)
        self.assertEqual(r.docs[0].data["args"], '["--a", "--b"]')

    def test_anchor_alias_warn(self):
        r = parse_ok("a: &x 1\nb: *x\n")
        self.assertEqual(len(r.warnings), 2)

    def test_block_scalar_warns_and_continues(self):
        r = parse_ok("script: |\n  echo hi\n  echo there\nnext: 1\n")
        self.assertEqual(r.docs[0].data, {"script": "echo hi\necho there", "next": 1})
        self.assertEqual(len(r.warnings), 1)

    def test_multi_documents_skip_empty(self):
        r = parse_ok("---\na: 1\n---\n# only comment\n---\nb: 2\n")
        self.assertEqual([(d.index, d.data) for d in r.docs], [(1, {"a": 1}), (2, {"b": 2})])

    def test_crlf_and_trailing_spaces(self):
        d = data("a: 1   \r\nb:\r\n  - x\r\n")
        self.assertEqual(d, {"a": 1, "b": ["x"]})

    def test_bom_is_ignored(self):
        self.assertEqual(data("\ufeffa: 1\n"), {"a": 1})

    def test_empty_inputs(self):
        for text in ("", "\n\n", "# c\n", "---\n"):
            r = parse_yaml_stream(text)
            self.assertEqual((r.docs, r.errors, r.warnings), ([], [], []), text)

    def test_tab_indent_is_error(self):
        r = parse_yaml_stream("a:\n\tb: 1\n")
        self.assertEqual(len(r.errors), 1)
        self.assertIn("탭", r.errors[0].message)
        self.assertEqual(r.errors[0].line, 2)

    def test_duplicate_key_is_error(self):
        r = parse_yaml_stream("a: 1\na: 2\n")
        self.assertEqual(len(r.errors), 1)
        self.assertIn("중복", r.errors[0].message)

    def test_unterminated_quote_is_error(self):
        self.assertEqual(len(parse_yaml_stream('a: "oops\n').errors), 1)

    def test_multiline_plain_scalar_is_error(self):
        self.assertEqual(len(parse_yaml_stream("a: hello\n  world\n").errors), 1)

    def test_dedent_mismatch_is_error(self):
        r = parse_yaml_stream("a:\n    b: 1\n  c: 2\n")
        self.assertEqual(len(r.errors), 1)
        self.assertEqual(r.errors[0].line, 3)

    def test_line_without_colon_is_error(self):
        self.assertEqual(len(parse_yaml_stream("a: 1\nnot a mapping\n").errors), 1)

    # 한 파일의 매니페스트 중 하나가 잘못돼도 다음 문서를 계속 검사한다. 대량 점검에서 한 오류가 다른 결과를 숨기지 않도록 한다.
    def test_bad_document_does_not_hide_others(self):
        r = parse_yaml_stream("a: 1\na: 2\n---\nb: 3\n")
        self.assertEqual(len(r.errors), 1)
        self.assertEqual(r.errors[0].document, 1)
        self.assertEqual([(d.index, d.data) for d in r.docs], [(2, {"b": 3})])

    def test_very_deep_nesting_does_not_crash(self):
        text = "".join("  " * i + "k:\n" for i in range(1500)) + "  " * 1500 + "v: 1\n"
        r = parse_yaml_stream(text)
        self.assertEqual(len(r.docs) + len(r.errors), 1)

    def test_json_single_list_and_error(self):
        self.assertEqual(len(parse_json_stream('{"kind":"Pod"}').docs), 1)
        r = parse_json_stream('{"kind":"List","items":[{"kind":"Pod"},{"kind":"Service"}]}')
        self.assertEqual([d.index for d in r.docs], [1, 2])
        self.assertEqual(len(parse_json_stream('[{"a":1},{"b":2}]').docs), 2)
        self.assertEqual(len(parse_json_stream("{bad").errors), 1)
        self.assertEqual(len(parse_json_stream("42").errors), 1)


class RuleTest(unittest.TestCase):
    def test_good_deployment_has_no_findings(self):
        self.assertEqual(lint(deploy()), [])

    def test_resources_missing(self):
        self.assertEqual(rules_of(lint(deploy(resources=False))), ["KL001", "KL002"])

    def test_only_requests_present(self):
        text = deploy(resources=False, container_extra="resources:\n  requests:\n    cpu: 1m")
        self.assertEqual(rules_of(lint(text)), ["KL001"])

    def test_image_tags(self):
        self.assertEqual(rules_of(lint(deploy(image="nginx:latest"))), ["KL003"])
        self.assertEqual(rules_of(lint(deploy(image="nginx"))), ["KL003"])
        self.assertEqual(lint(deploy(image="nginx@sha256:abcdef")), [])
        self.assertEqual(rules_of(lint(deploy(image="reg.test:5000/app"))), ["KL003"])
        self.assertEqual(lint(deploy(image="reg.test:5000/app:1.0")), [])

    def test_run_as_non_root(self):
        no_pod_sc = deploy().replace("      securityContext:\n        runAsNonRoot: true\n", "")
        self.assertEqual(rules_of(lint(no_pod_sc)), ["KL004"])
        with_uid = no_pod_sc.replace("      containers:", "      securityContext:\n        runAsUser: 1000\n      containers:")
        self.assertEqual(lint(with_uid), [])
        uid_zero = no_pod_sc.replace("      containers:", "      securityContext:\n        runAsUser: 0\n      containers:")
        self.assertEqual(rules_of(lint(uid_zero)), ["KL004"])
        override = deploy(container_extra="securityContext:\n  runAsNonRoot: false")
        self.assertEqual(rules_of(lint(override)), ["KL004"])

    def test_privileged(self):
        text = deploy(container_extra="securityContext:\n  privileged: true\n  runAsNonRoot: true")
        self.assertEqual(rules_of(lint(text)), ["KL005"])

    def test_probes(self):
        self.assertEqual(rules_of(lint(deploy(probes=False))), ["KL006", "KL007"])

    def test_job_and_cronjob_skip_probes(self):
        self.assertEqual(lint(deploy(kind="Job", probes=False)), [])

    def test_replicas(self):
        self.assertEqual(rules_of(lint(deploy(replicas=1))), ["KL008"])
        findings = lint(deploy(replicas=None))
        self.assertEqual(rules_of(findings), ["KL008"])
        self.assertIn("기본값 1", findings[0].message)
        self.assertEqual(rules_of(lint(deploy(kind="StatefulSet", replicas=1))), ["KL008"])
        self.assertEqual(lint(deploy(kind="DaemonSet")), [])
        self.assertEqual(lint(deploy(replicas=3)), [])

    def test_host_network_and_host_path(self):
        self.assertEqual(rules_of(lint(deploy(pod_extra="hostNetwork: true"))), ["KL009"])
        vol = "volumes:\n  - name: v\n    hostPath:\n      path: /data"
        findings = lint(deploy(pod_extra=vol))
        self.assertEqual(rules_of(findings), ["KL010"])
        self.assertTrue(findings[0].path.endswith("volumes[0]"))
        self.assertEqual(lint(deploy(pod_extra="hostNetwork: false")), [])

    def test_init_container_checks_image_but_not_probes(self):
        init = "initContainers:\n  - name: i\n    image: busybox:latest\n    resources:\n      requests:\n        cpu: 1m\n      limits:\n        cpu: 1m\n    securityContext:\n      runAsNonRoot: true"
        findings = lint(deploy(pod_extra=init))
        self.assertEqual(rules_of(findings), ["KL003"])
        self.assertIn("initContainers[0]", findings[0].path)

    def test_pod_and_cronjob_paths(self):
        pod = "apiVersion: v1\nkind: Pod\nmetadata:\n  name: p\nspec:\n  hostNetwork: true\n  containers:\n    - name: c\n      image: a:1\n"
        self.assertIn("KL009", rules_of(lint(pod)))
        cron = json.dumps({"kind": "CronJob", "metadata": {"name": "c"}, "spec": {"jobTemplate": {"spec": {"template": {"spec": {"containers": [{"name": "c", "image": "a:latest"}]}}}}}})
        r = parse_json_stream(cron)
        findings = analyze([("c.json", d) for d in r.docs])
        self.assertIn("KL003", rules_of(findings))
        self.assertTrue(all(f.path.startswith("spec.jobTemplate.spec.template.spec") for f in findings))

    def test_env_secrets(self):
        env = "env:\n  - name: DB_PASSWORD\n    value: fake-pass-1\n  - name: API-KEY\n    value: fake-key-2\n  - name: LOG_LEVEL\n    value: debug\n  - name: TOKEN\n    valueFrom:\n      secretKeyRef:\n        name: s\n        key: k\n  - name: PASSWORD\n    value: \"\""
        findings = lint(deploy(container_extra=env))
        self.assertEqual(rules_of(findings), ["KL012", "KL012"])
        blob = json.dumps([f.to_dict() for f in findings], ensure_ascii=False)
        for secret in ("fake-pass-1", "fake-key-2"):
            self.assertNotIn(secret, blob)

    def test_service_selector(self):
        svc = "---\napiVersion: v1\nkind: Service\nmetadata:\n  name: s\nspec:\n  selector:\n    app: {}\n"
        self.assertEqual(lint(deploy() + svc.format("a")), [])
        findings = lint(deploy() + svc.format("b"))
        self.assertEqual(rules_of(findings), ["KL011"])
        self.assertIn("app=b", findings[0].message)

    # Service가 고르는 대상은 라벨 한 개만 맞는 Pod가 아니다. selector의 모든 키-값 조건이 맞아야 한다.
    def test_service_selector_needs_all_pairs(self):
        svc = "---\nkind: Service\nmetadata:\n  name: s\nspec:\n  selector:\n    app: a\n    tier: web\n"
        self.assertEqual(rules_of(lint(deploy() + svc)), ["KL011"])

    def test_service_skipped_when_no_workload_in_namespace_or_empty_selector(self):
        svc_other_ns = "---\nkind: Service\nmetadata:\n  name: s\n  namespace: other\nspec:\n  selector:\n    app: zzz\n"
        self.assertEqual(lint(deploy() + svc_other_ns), [])
        svc_empty = "---\nkind: Service\nmetadata:\n  name: s\nspec:\n  type: ExternalName\n"
        self.assertEqual(lint(deploy() + svc_empty), [])
        self.assertEqual(lint("kind: Service\nmetadata:\n  name: s\nspec:\n  selector:\n    app: a\n"), [])

    def test_cross_file_service_check(self):
        a = parse_ok(deploy()).docs
        b = parse_ok("kind: Service\nmetadata:\n  name: s\nspec:\n  selector:\n    app: nope\n").docs
        findings = analyze([("a.yaml", a[0]), ("b.yaml", b[0])])
        self.assertEqual([(f.rule, f.file) for f in findings], [("KL011", "b.yaml")])

    def test_unknown_or_malformed_documents_are_ignored(self):
        text = "- just\n- a list\n---\nkind: ConfigMap\ndata:\n  a: b\n---\nkind: 5\n---\nkind: Deployment\nspec: oops\n"
        self.assertEqual(lint(text), [])

    def test_every_rule_has_severity_and_title(self):
        for rule, (sev, title) in RULES.items():
            self.assertIn(sev, ("INFO", "LOW", "MEDIUM", "HIGH"))
            self.assertTrue(title)


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class CliTest(unittest.TestCase):
    def test_clean_sample(self):
        code, out, _ = run_cli("check", str(SAMPLES / "set1_clean"), "--fail-on", "low")
        self.assertEqual(code, 0)
        self.assertIn("지적 사항이 없습니다", out)

    def test_risky_sample_counts(self):
        code, out, _ = run_cli("check", str(SAMPLES / "set2_risky"), "--format", "json")
        self.assertEqual(code, 0)
        rep = json.loads(out)
        self.assertEqual(rep["summary"]["total"], 17)
        self.assertEqual(rep["summary"]["by_severity"], {"HIGH": 5, "MEDIUM": 7, "LOW": 5, "INFO": 0})
        self.assertEqual(rep["summary"]["by_rule"]["KL003"], 3)
        self.assertEqual(rep["summary"]["total"], len(rep["findings"]))

    def test_mixed_sample_counts_and_order(self):
        code, out, _ = run_cli("check", str(SAMPLES / "set3_mixed"), "--format", "json")
        rep = json.loads(out)
        self.assertEqual(rep["summary"]["total"], 9)
        self.assertEqual([f["format"] for f in rep["files"]], ["json", "yaml"])
        self.assertEqual(rep["summary"]["by_rule"]["KL011"], 1)
        self.assertEqual(rep["summary"]["by_rule"]["KL900"], 1)

    def test_fail_on_thresholds(self):
        risky = str(SAMPLES / "set2_risky")
        self.assertEqual(run_cli("check", risky, "--fail-on", "high")[0], 1)
        self.assertEqual(run_cli("check", risky, "--fail-on", "low")[0], 1)
        self.assertEqual(run_cli("check", risky, "--fail-on", "none")[0], 0)
        self.assertEqual(run_cli("check", str(SAMPLES / "set1_clean"), "--fail-on", "low")[0], 0)

    def test_info_only_does_not_fail(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "a.yaml"
            p.write_text("kind: ConfigMap\ndata:\n  x: [1, 2]\n", encoding="utf-8")
            code, out, _ = run_cli("check", str(p), "--format", "json", "--fail-on", "low")
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["summary"]["by_rule"], {"KL900": 1})

    def test_parse_error_is_reported_as_high_finding(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bad.yaml"
            p.write_text("a: 1\na: 2\n", encoding="utf-8")
            code, out, _ = run_cli("check", str(p), "--format", "json", "--fail-on", "high")
            self.assertEqual(code, 1)
            self.assertEqual(json.loads(out)["findings"][0]["rule"], "KL901")

    def test_input_errors_exit_2(self):
        code, _, err = run_cli("check", str(SAMPLES / "nope.yaml"))
        self.assertEqual(code, 2)
        self.assertIn("읽을 수 없습니다", err)
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run_cli("check", tmp)[0], 2)
            bin_file = Path(tmp) / "b.yaml"
            bin_file.write_bytes(b"\xff\xfe\x00bad")
            code, _, err = run_cli("check", str(bin_file))
            self.assertEqual(code, 2)
            self.assertIn("UTF-8", err)

    def test_directory_expansion(self):
        files = collect_files([str(SAMPLES / "set3_mixed")])
        self.assertEqual([Path(f).name for f in files], ["job.json", "mixed.yaml"])

    def test_secrets_never_appear_in_output(self):
        fakes = ("hunter2-fake-password", "FAKE_TOKEN_abc123", "FAKE_SECRET_xyz789")
        for fmt in ("md", "json"):
            for sample in ("set2_risky", "set3_mixed"):
                _, out, err = run_cli("check", str(SAMPLES / sample), "--format", fmt)
                for fake in fakes:
                    self.assertNotIn(fake, out)
                    self.assertNotIn(fake, err)

    def test_markdown_report_content(self):
        _, out, _ = run_cli("check", str(SAMPLES / "set2_risky"))
        self.assertTrue(out.startswith("# K8sLint 리포트"))
        for token in ("KL005", "KL012", "| 규칙 | 심각도 |", "legacy-api"):
            self.assertIn(token, out)

    def test_json_schema_keys(self):
        _, out, _ = run_cli("check", str(SAMPLES / "set3_mixed"), "--format", "json")
        rep = json.loads(out)
        self.assertEqual(list(rep), ["tool", "version", "files", "summary", "findings"])
        self.assertEqual(list(rep["findings"][0]),
                         ["rule", "severity", "message", "file", "document", "kind", "name",
                          "namespace", "path", "container"])
        self.assertEqual(list(rep["files"][0]), ["path", "format", "documents"])

    def test_no_network_or_third_party_imports(self):
        banned = ("socket", "urllib", "http", "requests", "yaml", "subprocess")
        for py in (ROOT / "src" / "k8slint").glob("*.py"):
            text = py.read_text(encoding="utf-8")
            for line in text.splitlines():
                stripped = line.strip()
                if stripped.startswith(("import ", "from ")):
                    mod = stripped.split()[1].split(".")[0]
                    self.assertNotIn(mod, banned, f"{py.name}: {stripped}")


if __name__ == "__main__":
    unittest.main()
