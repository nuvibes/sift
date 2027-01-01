import { api } from '$lib/api/client';
import { bridge } from '$lib/bridge';
import { isNewer } from '$lib/shell/version-order';
import { settingChanges } from '$lib/library/changes.svelte';
import { sayAgo } from '$lib/shell/when';

export const WHATS_NEW_PAGE = 'https://nuvibes.github.io/sift/whats-new/';

export interface UpdateState {
	current_version: string;
	latest_version: string | null;
	update_available: boolean;
	notes: string;
	installed_notes: string;
	release_page: string;
	last_checked: number;
	dismissed: boolean;
	last_check: string | null;
}

export class Updates {
	state = $state<UpdateState | null>(null);
	loaded = $state(false);
	unavailable = $state(false);
	failure = $state<unknown>(null);
	here = $state<string | null>(null);

	async load(): Promise<void> {
		void this.readHere();
		try {
			this.state = await api.get<UpdateState>('/update/check');
			this.unavailable = false;
		} catch (error) {
			[this.unavailable, this.failure] = [true, error];
		} finally {
			this.loaded = true;
		}
	}

	async readHere(): Promise<void> {
		this.here = await bridge.shellVersion();
	}

	get behindHere(): boolean {
		const latest = this.state?.latest_version;
		return this.here !== null && !!latest && isNewer(latest, this.here);
	}

	get waiting(): boolean {
		return this.state?.update_available === true || this.behindHere;
	}

	get shouldNotify(): boolean {
		return this.state !== null && this.waiting && !this.state.dismissed;
	}

	async dismiss(): Promise<void> {
		const version = this.state?.latest_version;
		if (!version) return;
		try {
			await api.post('/update/dismiss', { body: { version } });
			this.state = { ...this.state!, dismissed: true };
		} catch {}
	}
}

export const updates = new Updates();

settingChanges.subscribe(() => {
	if (updates.loaded) void updates.load();
});

export function describeLastChecked(at: number, now: number = Date.now()): string {
	if (at === 0) return '';
	const seconds = now / 1000;
	return sayAgo(at, seconds);
}

export type NotesInline =
	{ kind: 'text' | 'strong' | 'code'; text: string } | { kind: 'link'; text: string; href: string };

type NotesBlock =
	| { kind: 'heading'; level: 1 | 2 | 3; inline: NotesInline[] }
	| { kind: 'paragraph'; inline: NotesInline[] }
	| { kind: 'list'; ordered: boolean; items: NotesInline[][] }
	| { kind: 'code'; text: string };

const BULLET = /^\s{0,3}(?:[-*+]|(\d{1,9})[.)])\s+(.*)$/;
const HEADING = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const FENCE = /^\s{0,3}(```|~~~)/;
const RULE = /^\s{0,3}(?:[-*_]\s*){3,}$/;

export function notesBlocks(markdown: string, page: string): NotesBlock[] {
	const blocks: NotesBlock[] = [];
	const lines = markdown.replace(/\r\n?/g, '\n').split('\n');
	let paragraph: string[] = [];
	let list: { ordered: boolean; items: string[] } | null = null;

	const flush = () => {
		if (paragraph.length > 0) {
			blocks.push({ kind: 'paragraph', inline: inlineRuns(paragraph.join(' '), page) });
			paragraph = [];
		}
		if (list !== null) {
			const { ordered, items } = list;
			blocks.push({ kind: 'list', ordered, items: items.map((item) => inlineRuns(item, page)) });
			list = null;
		}
	};

	for (let at = 0; at < lines.length; at += 1) {
		const line = lines[at] as string;
		const fence = FENCE.exec(line);
		if (fence !== null) {
			flush();
			const code: string[] = [];
			for (
				at += 1;
				at < lines.length && !(lines[at] as string).trimStart().startsWith(fence[1] as string);
				at += 1
			) {
				code.push(lines[at] as string);
			}
			blocks.push({ kind: 'code', text: code.join('\n') });
			continue;
		}
		if (line.trim() === '' || RULE.test(line)) {
			flush();
			continue;
		}
		const heading = HEADING.exec(line);
		if (heading !== null) {
			flush();
			const level = Math.min((heading[1] as string).length, 3) as 1 | 2 | 3;
			blocks.push({ kind: 'heading', level, inline: inlineRuns(heading[2] as string, page) });
			continue;
		}
		const bullet = BULLET.exec(line);
		if (bullet !== null) {
			const ordered = bullet[1] !== undefined;
			if (paragraph.length > 0 || (list !== null && list.ordered !== ordered)) flush();
			list ??= { ordered, items: [] };
			list.items.push(bullet[2] as string);
			continue;
		}
		if (list !== null && /^\s/.test(line)) {
			const last = list.items.length - 1;
			list.items[last] = `${list.items[last]} ${line.trim()}`;
			continue;
		}
		if (list !== null) flush();
		paragraph.push(line.trim());
	}
	flush();
	return blocks;
}

const LINK = /^!?\[([^\]\n]*)\]\(\s*<?([^)\s>]*)>?(?:\s+"[^"\n]*")?\s*\)/;
const LINK_WINDOW = 2048;

export function inlineRuns(text: string, page: string): NotesInline[] {
	const runs: NotesInline[] = [];
	let plain = '';
	const keep = (run: NotesInline) => {
		if (plain !== '') runs.push({ kind: 'text', text: plain });
		plain = '';
		runs.push(run);
	};
	const unclosed = new Set<string>();
	const closing = (marker: string, from: number): number => {
		if (unclosed.has(marker)) return -1;
		const found = text.indexOf(marker, from);
		if (found === -1) unclosed.add(marker);
		return found;
	};

	let at = 0;
	while (at < text.length) {
		const ch = text[at] as string;
		if (ch === '`') {
			let ticks = 1;
			while (text[at + ticks] === '`') ticks += 1;
			const marker = '`'.repeat(ticks);
			const end = closing(marker, at + ticks);
			if (end > at + ticks) {
				keep({ kind: 'code', text: text.slice(at + ticks, end).trim() });
				at = end + ticks;
			} else {
				plain += marker;
				at += ticks;
			}
			continue;
		}
		if ((ch === '*' || ch === '_') && text[at + 1] === ch) {
			const marker = ch + ch;
			const end = closing(marker, at + 2);
			if (end > at + 2 && (text[at + 2] as string).trim() !== '') {
				keep({ kind: 'strong', text: text.slice(at + 2, end) });
				at = end + 2;
			} else {
				plain += marker;
				at += 2;
			}
			continue;
		}
		if (ch === '[' || (ch === '!' && text[at + 1] === '[')) {
			const link = LINK.exec(text.slice(at, at + LINK_WINDOW));
			if (link !== null) {
				const words = link[1] as string;
				const href = link[2] as string;
				const kept = href === WHATS_NEW_PAGE || (page !== '' && href === page);
				if (ch !== '!' && kept) keep({ kind: 'link', text: words || href, href });
				else plain += words;
				at += link[0].length;
				continue;
			}
		}
		plain += ch;
		at += 1;
	}
	if (plain !== '') runs.push({ kind: 'text', text: plain });
	return runs;
}
