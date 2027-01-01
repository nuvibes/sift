// SPDX-License-Identifier: AGPL-3.0-or-later
import { settingsPath } from '$lib/settings-ui/sections';

export type ActivityTab = 'tasks' | 'history' | 'log';

const TABS: readonly ActivityTab[] = ['tasks', 'history', 'log'];

interface Landing {
	tab: ActivityTab;
	verb?: string;
	decisions?: boolean;
}

export const OWNED: Readonly<Record<string, Landing>> = {
	'activity.history': { tab: 'history' },
	'activity.saved': { tab: 'history', verb: 'saved' },
	'activity.runs': { tab: 'history', verb: 'ran' },
	'activity.decisions': { tab: 'history', decisions: true },
	'performance.scan_history': { tab: 'history', verb: 'ran' },
	'activity.log': { tab: 'log' },
	'activity.log.lines': { tab: 'log' },
	'activity.log.settings': { tab: 'log' },
	'activity.recorder': { tab: 'log' },
	'activity.recorder.verdict': { tab: 'log' },
	'logs.detail': { tab: 'log' },
	'logs.keep_mb': { tab: 'log' },
	'logs.hide_personal': { tab: 'log' },
	'download.verbose': { tab: 'log' }
};

export function landingFor(search: string, hash: string): Landing {
	const key = decodeURIComponent(hash.replace(/^#/, ''));
	if (key !== '') return OWNED[key] ?? { tab: 'tasks' };
	const show = new URLSearchParams(search).get('show');
	return { tab: TABS.includes(show as ActivityTab) ? (show as ActivityTab) : 'tasks' };
}

export function addressOf(tab: ActivityTab): string {
	return settingsPath({ section: 'tasks', show: tab === 'tasks' ? undefined : tab });
}
