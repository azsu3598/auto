import json
import re
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]


class BrokerTestInfrastructureTests(unittest.TestCase):
    """The temporary stack that runs the baseline and one approved plan, then is deleted."""

    @classmethod
    def setUpClass(cls):
        cls.t = json.loads((ROOT / "infra/live-broker-test.yaml").read_text(encoding="utf-8"))
        cls.resources = cls.t["Resources"]
        cls.container = cls.resources["PlanTaskDefinition"]["Properties"]["ContainerDefinitions"][0]
        cls.env = {e["Name"]: e["Value"] for e in cls.container["Environment"]}

    def test_only_the_plan_task_can_order_and_its_command_is_fixed(self):
        self.assertEqual("HasPlan", self.resources["PlanTaskDefinition"]["Condition"])
        self.assertEqual("1", self.env["LIVE_ORDER_ENABLED"])
        self.assertEqual(["live-plan-run", "--plan-id", {"Ref": "PlanId"}, "--confirm",
                          "RUN_APPROVED_BROKER_TEST_PLAN"], self.container["Command"])
        self.assertEqual("real", self.env["KIWOOM_MODE"])
        self.assertEqual("stock-automation-live", self.env["LIVE_ORDER_TABLE"])
        # The user's A5 limits, same as live-locked.yaml.
        self.assertEqual(("100000", "200000", "5000", "2", "1"), tuple(self.env[name] for name in (
            "LIVE_MAX_ORDER_AMOUNT", "LIVE_MAX_TOTAL_EXPOSURE", "LIVE_MAX_DAILY_LOSS",
            "LIVE_MAX_OPEN_POSITIONS", "LIVE_MAX_DAILY_BUY_ORDERS_PER_CODE")))

    def test_baseline_uses_the_locked_task_and_cannot_order(self):
        target = self.resources["BaselineSchedule"]["Properties"]["Target"]
        self.assertEqual({"Ref": "LiveTaskDefinitionArn"}, target["EcsParameters"]["TaskDefinitionArn"])
        self.assertIn("live-account-baseline", target["Input"]["Fn::Sub"])
        self.assertIn("PROTECT_EXISTING_HOLDINGS", target["Input"]["Fn::Sub"])

    def test_schedules_run_once_in_the_nat_window_without_retry_or_public_ip(self):
        patterns = {"BaselineRunAt": None, "PlanRunAt": None}
        for name in patterns:
            patterns[name] = re.compile(self.t["Parameters"][name]["AllowedPattern"])
            self.assertEqual("", self.t["Parameters"][name]["Default"])
        self.assertTrue(patterns["PlanRunAt"].fullmatch("2026-11-04T14:45:00"))
        for value in ("2026-11-04T14:40:00", "2026-11-04T14:51:00", "2026-11-04T10:30:00", "2026-11-04T14:45"):
            self.assertIsNone(patterns["PlanRunAt"].fullmatch(value), value)
        self.assertTrue(patterns["BaselineRunAt"].fullmatch("2026-11-03T14:45:00"))
        self.assertIsNone(patterns["BaselineRunAt"].fullmatch("2026-11-03T15:30:00"))
        for name in ("BaselineSchedule", "PlanSchedule"):
            schedule = self.resources[name]["Properties"]
            self.assertTrue(schedule["ScheduleExpression"]["Fn::Sub"].startswith("at("))
            self.assertEqual("Asia/Seoul", schedule["ScheduleExpressionTimezone"])
            self.assertEqual({"Mode": "OFF"}, schedule["FlexibleTimeWindow"])
            self.assertEqual(0, schedule["Target"]["RetryPolicy"]["MaximumRetryAttempts"])
            network = schedule["Target"]["EcsParameters"]["NetworkConfiguration"]["AwsvpcConfiguration"]
            self.assertEqual("DISABLED", network["AssignPublicIp"])

    def test_scheduler_role_can_only_run_these_tasks_and_pass_the_live_roles(self):
        statements = self.resources["SchedulerRole"]["Properties"]["Policies"][0]["PolicyDocument"]["Statement"]
        self.assertEqual({"ecs:RunTask", "iam:PassRole"}, {s["Action"] for s in statements})
        run = next(s for s in statements if s["Action"] == "ecs:RunTask")
        self.assertEqual({"Ref": "LiveClusterArn"}, run["Condition"]["ArnEquals"]["ecs:cluster"])
        passed = next(s for s in statements if s["Action"] == "iam:PassRole")
        self.assertEqual([{"Ref": "LiveExecutionRoleArn"}, {"Ref": "LiveTaskRoleArn"}], passed["Resource"])
        self.assertEqual("ecs-tasks.amazonaws.com", passed["Condition"]["StringEquals"]["iam:PassedToService"])
        types = {r["Type"] for r in self.resources.values()}
        for forbidden in ("AWS::ECS::Service", "AWS::Lambda::Function", "AWS::EC2::Instance",
                          "AWS::DynamoDB::Table", "AWS::Events::Rule"):
            self.assertNotIn(forbidden, types)
        self.assertNotIn("paper", json.dumps(self.t).replace("paper subnet", "").replace("paper afternoon", ""))

    def test_backstop_turns_the_kill_switch_on_with_the_locked_task_even_if_the_plan_never_ran(self):
        backstop = self.resources["KillSwitchBackstopSchedule"]
        self.assertEqual("HasPlan", backstop["Condition"])
        target = backstop["Properties"]["Target"]
        self.assertEqual({"Ref": "LiveTaskDefinitionArn"}, target["EcsParameters"]["TaskDefinitionArn"])
        command = json.loads(target["Input"]["Fn::Sub"])["containerOverrides"][0]["command"]
        self.assertEqual(["live-kill-switch", "--state", "ON", "--account-alias", "${ApprovedAccountAlias}"], command)
        self.assertGreater(target["RetryPolicy"]["MaximumRetryAttempts"], 0)
        self.assertEqual("DISABLED", target["EcsParameters"]["NetworkConfiguration"]["AwsvpcConfiguration"]["AssignPublicIp"])
        pattern = re.compile(self.t["Parameters"]["PlanKillSwitchAt"]["AllowedPattern"])
        self.assertTrue(pattern.fullmatch("2026-11-09T15:10:00"))
        for value in ("2026-11-09T14:50:00", "2026-11-09T16:30:00"):
            self.assertIsNone(pattern.fullmatch(value), value)
        # A plan without its backstop creates neither the order task nor the schedule.
        self.assertIn({"Fn::Not": [{"Fn::Equals": [{"Ref": "PlanKillSwitchAt"}, ""]}]},
                      self.t["Conditions"]["HasPlan"]["Fn::And"])

    def test_image_is_pinned_by_digest(self):
        pattern = re.compile(self.t["Parameters"]["ImageUri"]["AllowedPattern"])
        registry = "123456789012.dkr.ecr.ap-northeast-2.amazonaws.com/stock-automation"
        self.assertTrue(pattern.fullmatch(registry + "@sha256:" + "a" * 64))
        self.assertIsNone(pattern.fullmatch(registry + ":live-20261105"))

    def test_container_is_hardened_like_the_locked_task(self):
        self.assertEqual("65534:65534", self.container["User"])
        self.assertTrue(self.container["ReadonlyRootFilesystem"])
        self.assertEqual(["ALL"], self.container["LinuxParameters"]["Capabilities"]["Drop"])
        self.assertEqual(120, self.container["StopTimeout"])


if __name__ == "__main__":
    unittest.main()
