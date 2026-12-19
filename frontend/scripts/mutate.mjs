// Target observable protocol faults. Never edit the working source tree.
import { spawnSync } from "node:child_process";
import {
	copyFileSync,
	mkdtempDisposableSync,
	readFileSync,
	writeFileSync,
} from "node:fs";

const faults = [
	["accept another service", 'body.service === "metron"', "true"],
	["ignore unhealthy status", 'body.status === "ok"', "true"],
	["reject HTTP 200", "response.status !== 200", "response.status === 200"],
	["ignore content type", 'type !== "application/json"', "false"],
	["hide malformed JSON", "error instanceof SyntaxError", "false"],
	["late timeout", "5000", "5001"],
];

using sandbox = mkdtempDisposableSync("mutation-");
const source = readFileSync("src/api/health.ts", "utf8");
const suite = `${sandbox.path}/health.test.ts`;
copyFileSync("src/api/health.test.ts", suite);

function failures(code, id) {
	const file = `${sandbox.path}/result-${id}.json`;
	writeFileSync(`${sandbox.path}/health.ts`, code);
	const result = spawnSync(
		"vitest",
		["run", suite, "--reporter=json", `--outputFile=${file}`],
		{
			encoding: "utf8",
			timeout: 15000,
		},
	);
	if (result.error) throw result.error;
	const report = JSON.parse(readFileSync(file, "utf8"));
	if (
		!report.numTotalTests ||
		(report.numFailedTests === 0 && result.status !== 0)
	) {
		throw new Error(result.stderr || "Test runner did not complete");
	}
	return report.numFailedTests;
}

if (failures(source, "baseline"))
	throw new Error("Fix baseline test failures first");
for (const [id, [name, before, after]] of faults.entries()) {
	if (source.split(before).length !== 2)
		throw new Error(`Update mutation: ${name}`);
	const killed = failures(source.replace(before, after), id) > 0;
	console.log(killed ? "Detected" : "Survived", name);
	if (!killed) process.exitCode = 1;
}
