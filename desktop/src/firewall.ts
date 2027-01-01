import { execFile } from 'node:child_process';

export type FirewallState = 'open' | 'closed' | 'unknown';

export type NetworkCategory = 'Private' | 'Public' | 'Domain';

export type FirewallScope = 'private' | 'any';

export interface FirewallReport {
	state: FirewallState;
	networks: NetworkCategory[] | null;
	scope: FirewallScope | null;
}

export const RULE_NAME = 'Sift';

export const TUNNEL_RULE_NAME = 'Sift tunnel';

const READ_TIMEOUT_MS = 15_000;

const ELEVATE_TIMEOUT_MS = 180_000;

export type Runner = (script: string, timeoutMs: number) => Promise<string | null>;

function encoded(script: string): string {
	return Buffer.from(script, 'utf16le').toString('base64');
}

function portOrThrow(port: number): number {
	if (!Number.isInteger(port) || port < 1 || port > 65535) {
		throw new Error(`not a port: ${port}`);
	}
	return port;
}

function readScript(port: number): string {
	return [
		"$ErrorActionPreference = 'SilentlyContinue'",
		'$categories = @(Get-NetConnectionProfile | ForEach-Object { "$($_.NetworkCategory)" })',
		'Write-Output ("networks: " + ($categories -join ","))',
		`$rules = @(Get-NetFirewallRule -DisplayName '${RULE_NAME}')`,
		'foreach ($rule in $rules) {',
		"  if ($rule.Enabled -ne 'True') { continue }",
		"  if ($rule.Direction -ne 'Inbound') { continue }",
		"  if ($rule.Action -ne 'Allow') { continue }",
		'  foreach ($filter in @($rule | Get-NetFirewallPortFilter)) {',
		`    if (@($filter.LocalPort) -contains '${port}') { Write-Output ("open " + "$($rule.Profile)"); exit 0 }`,
		'  }',
		'}',
		"Write-Output 'closed'"
	].join('\n');
}

function createScript(port: number, scope: FirewallScope = 'private'): string {
	const profile = scope === 'any' ? 'Any' : 'Private';
	return [
		"$ErrorActionPreference = 'Stop'",
		'try {',
		`  Remove-NetFirewallRule -DisplayName '${RULE_NAME}' -ErrorAction SilentlyContinue`,
		`  New-NetFirewallRule -DisplayName '${RULE_NAME}' -Direction Inbound -LocalPort ${port}` +
			` -Protocol TCP -Action Allow -Profile ${profile} -RemoteAddress LocalSubnet | Out-Null`,
		`  Remove-NetFirewallRule -DisplayName '${TUNNEL_RULE_NAME}' -ErrorAction SilentlyContinue`,
		'  exit 0',
		'} catch { exit 1 }'
	].join('\n');
}

function elevateScript(inner: string): string {
	return [
		'try {',
		"  $started = Start-Process -FilePath 'powershell.exe' -Verb RunAs -WindowStyle Hidden" +
			' -Wait -PassThru -ErrorAction Stop -ArgumentList' +
			` '-NoProfile','-NonInteractive','-EncodedCommand','${encoded(inner)}'`,
		'  exit $started.ExitCode',
		'} catch { exit 5 }'
	].join('\n');
}

const powershell: Runner = (script, timeoutMs) =>
	new Promise((resolve) => {
		execFile(
			'powershell.exe',
			['-NoProfile', '-NonInteractive', '-EncodedCommand', encoded(script)],
			{ timeout: timeoutMs, windowsHide: true },
			(error, stdout) => resolve(error ? null : stdout)
		);
	});

function categoriesIn(line: string | undefined): NetworkCategory[] | null {
	if (line === undefined) return null;
	const named = line
		.slice('networks:'.length)
		.split(',')
		.map((one) => one.trim());
	const known: NetworkCategory[] = [];
	for (const one of named) {
		if (one === 'Private' || one === 'Public') known.push(one);
		else if (one === 'DomainAuthenticated' || one === 'Domain') known.push('Domain');
	}
	return known;
}

function scopeOf(profile: string): FirewallScope {
	const named = profile.split(',').map((one) => one.trim());
	if (named.includes('Any') || named.includes('Public')) return 'any';
	return 'private';
}

export async function firewallState(
	port: number,
	run: Runner = powershell
): Promise<FirewallReport> {
	const answer = await run(readScript(portOrThrow(port)), READ_TIMEOUT_MS);
	if (answer === null) return { state: 'unknown', networks: null, scope: null };
	const lines = answer
		.split(/\r?\n/)
		.map((one) => one.trim())
		.filter(Boolean);
	const networks = categoriesIn(lines.find((one) => one.startsWith('networks:')));
	const last = lines[lines.length - 1] ?? '';
	if (last.startsWith('open')) {
		return { state: 'open', networks, scope: scopeOf(last.slice('open'.length)) };
	}
	if (last === 'closed') return { state: 'closed', networks, scope: null };
	return { state: 'unknown', networks: null, scope: null };
}

export async function openFirewall(
	port: number,
	run: Runner = powershell,
	scope: FirewallScope = 'private'
): Promise<FirewallReport> {
	const checked = portOrThrow(port);
	await run(elevateScript(createScript(checked, scope)), ELEVATE_TIMEOUT_MS);
	return firewallState(checked, run);
}

export const scripts = { read: readScript, create: createScript, elevate: elevateScript };
