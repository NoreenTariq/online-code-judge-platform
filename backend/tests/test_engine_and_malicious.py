import importlib.util
import os
from pathlib import Path
import pytest

from app.core.comparison import map_test_case_verdict
from app.services.runner_client import execute_single

RUNNER_APP_PATH = Path(__file__).resolve().parents[2] / "runner" / "app.py"
_spec = importlib.util.spec_from_file_location("ocj_runner_app", RUNNER_APP_PATH)
assert _spec and _spec.loader
runner_app = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(runner_app)


def test_runner_protocol_encoding_and_classification():
    payload = runner_app.build_ocj_payload("R", "python", 2000, 262144, 65536, b"print(1)", b"42")
    assert payload.startswith(b"OCJ1R")
    assert runner_app.classify_run_status({"oom_killed": True}) == "MLE"
    assert runner_app.classify_run_status({"ole": True}) == "OLE"
    assert runner_app.classify_run_status({"timed_out": True}) == "TLE"
    assert runner_app.classify_run_status({"exit_code": 1, "signal": 0}) == "RE"
    assert runner_app.classify_run_status({"exit_code": 0, "signal": 0}) == "OK"


RUN_LIVE_SANDBOX = os.getenv("RUN_SANDBOX_TESTS", "0") == "1"


@pytest.mark.skipif(not RUN_LIVE_SANDBOX, reason="Set RUN_SANDBOX_TESTS=1 with runner container up to run live sandbox tests")
@pytest.mark.parametrize(
    "lang,ac_code,wa_code,ce_code,re_code,tle_code",
    [
        (
            "python",
            "print(int(input()) * 2)",
            "print(999)",
            "def broken(:\n",
            "print(1 // 0)",
            "while True:\n    pass",
        ),
        (
            "cpp",
            "#include <iostream>\nint main(){int x; std::cin>>x; std::cout<<x*2; return 0;}",
            "#include <iostream>\nint main(){std::cout<<999; return 0;}",
            "int main( { return 0; }",
            "int main(){volatile int* p=0; *p=1; return 0;}",
            "int main(){while(true){} return 0;}",
        ),
        (
            "c",
            "#include <stdio.h>\nint main(){int x; scanf(\"%d\",&x); printf(\"%d\",x*2); return 0;}",
            "#include <stdio.h>\nint main(){printf(\"999\"); return 0;}",
            "int main( { return 0; }",
            "#include <stdlib.h>\nint main(){abort(); return 0;}",
            "int main(){while(1){} return 0;}",
        ),
        (
            "java",
            "import java.util.*; public class Main { public static void main(String[] a){ Scanner s=new Scanner(System.in); System.out.println(s.nextInt()*2); } }",
            "public class Main { public static void main(String[] a){ System.out.println(999); } }",
            "public class Main { broken }",
            "public class Main { public static void main(String[] a){ System.out.println(1/0); } }",
            "public class Main { public static void main(String[] a){ while(true){} } }",
        ),
        (
            "javascript",
            "const fs=require('fs'); console.log(Number(fs.readFileSync(0,'utf8').trim())*2);",
            "console.log(999);",
            "function broken( {",
            "throw new Error('boom');",
            "while(true){}",
        ),
    ],
)
def test_live_all_languages_all_verdicts(lang, ac_code, wa_code, ce_code, re_code, tle_code):
    r_ac = execute_single(lang, ac_code, "21\n", time_limit_ms=2000)
    assert map_test_case_verdict(r_ac["status"], "42", r_ac["stdout"]) == "Accepted"

    r_wa = execute_single(lang, wa_code, "21\n", time_limit_ms=2000)
    assert map_test_case_verdict(r_wa["status"], "42", r_wa["stdout"]) == "Wrong Answer"

    r_ce = execute_single(lang, ce_code, "21\n", time_limit_ms=2000)
    if lang in ("python", "javascript"):
        assert r_ce["status"] == "RE"
    else:
        assert r_ce["compiled"] is False

    r_re = execute_single(lang, re_code, "21\n", time_limit_ms=2000)
    assert r_re["status"] == "RE"

    r_tle = execute_single(lang, tle_code, "21\n", time_limit_ms=1000)
    assert r_tle["status"] == "TLE"


@pytest.mark.skipif(not RUN_LIVE_SANDBOX, reason="Set RUN_SANDBOX_TESTS=1 with runner container up to run malicious sandbox tests")
def test_live_malicious_payloads_contained():
    # 1. Memory bomb -> MLE
    mle = execute_single("python", "a = bytearray(300 * 1024 * 1024)", "", time_limit_ms=3000, memory_limit_mb=64)
    assert mle["status"] == "MLE"

    # 2. Huge output -> OLE
    ole = execute_single("python", "while True:\n    print('A' * 4096)", "", time_limit_ms=3000, output_limit_bytes=8192)
    assert ole["status"] == "OLE"

    # 3. Fork bomb -> blocked by pids-limit (RE or TLE, host intact)
    fork = execute_single("python", "import os\nfor _ in range(200):\n    os.fork()", "", time_limit_ms=1500)
    assert fork["status"] in ("RE", "TLE")

    # 4. Network access -> blocked by --network=none
    net = execute_single("python", "import socket; socket.create_connection(('1.1.1.1', 80), timeout=1)", "", time_limit_ms=2000)
    assert net["status"] == "RE"

    # 5. Read host secrets / env -> empty env & no host files
    env_probe = execute_single("python", "import os; print(sorted(os.environ.keys()))", "", time_limit_ms=2000)
    assert "SECRET_KEY" not in env_probe["stdout"] and "GROQ_API_KEY" not in env_probe["stdout"]

    # 6. Disk fill -> blocked by read-only + small tmpfs
    disk = execute_single("python", "open('/tmp/fill', 'wb').write(b'x' * (64 * 1024 * 1024))", "", time_limit_ms=2000)
    assert disk["status"] == "RE"

    # 7. Find test files -> no test files on disk
    find_tc = execute_single("python", "import os; print(os.listdir('/work'), os.listdir('/tmp'))", "", time_limit_ms=2000)
    assert "hidden" not in find_tc["stdout"].lower()
