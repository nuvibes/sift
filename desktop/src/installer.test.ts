/* The installer's own script: what it leaves behind of Windows' firewall. */

import * as fs from 'node:fs';
import * as path from 'node:path';

import { describe, expect, it } from 'vitest';

import { RULE_NAME, TUNNEL_RULE_NAME } from './firewall';

const SCRIPT = fs.readFileSync(path.join(__dirname, '..', 'installer', 'installer.nsh'), 'utf8');

/** The uninstall macro's body, from its start to its end. */
function uninstallBody(): string {
	const start = SCRIPT.indexOf('!macro customUnInstall');
	expect(start).toBeGreaterThan(-1);
	return SCRIPT.slice(start, SCRIPT.indexOf('!macroend', start));
}

/** A define's value as NSIS hands it on, with `$$` read as the dollar sign it stands for. */
function defined(name: string): string {
	const found = new RegExp(`^!define ${name} "(.*)"$`, 'm').exec(SCRIPT);
	expect(found).not.toBeNull();
	return (found as RegExpExecArray)[1] as string;
}

function rulesGone(): string {
	return defined('SIFT_RULES_GONE')
		.replace('${SIFT_RULE_NAMES}', defined('SIFT_RULE_NAMES'))
		.replaceAll('$$', '$');
}

describe('the firewall', () => {
	it('is given no rule by the installer', () => {
		expect(SCRIPT).not.toContain('New-NetFirewallRule');
		expect(SCRIPT).not.toMatch(/netsh\s+advfirewall\s+firewall\s+add/i);
	});

	it('keeps no rule of Sift once it is uninstalled, by either name', () => {
		const body = uninstallBody();
		const removal = body.indexOf('${SIFT_RULES_GONE}');
		expect(removal).toBeGreaterThan(body.indexOf('${ifNot} ${isUpdated}'));
		expect(removal).toBeLessThan(body.lastIndexOf('${endIf}'));

		const script = rulesGone();
		const names = `'${RULE_NAME}','${TUNNEL_RULE_NAME}'`;
		expect(script).toContain(`Get-NetFirewallRule -DisplayName ${names}`);
		expect(script).toContain(`Remove-NetFirewallRule -DisplayName ${names.replaceAll("'", "''")}`);
	});

	/* A per-user uninstall has no rights over the firewall: only the removal is elevated, and only
	 * while a rule of Sift's is there to remove. */
	it('asks for the administrator prompt only when a rule is there', () => {
		const script = rulesGone();
		const check = script.indexOf('{ exit 0 }');
		expect(check).toBeGreaterThan(-1);
		expect(check).toBeLessThan(script.indexOf('-Verb RunAs'));
		expect(script).toContain('-Wait');
		expect(script).not.toContain('"');
	});
});
