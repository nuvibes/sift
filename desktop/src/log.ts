import * as fs from 'node:fs';
import * as path from 'node:path';

import { shellLogFile } from './paths';

export type Fields = Record<string, string | number | boolean | null | undefined>;

export type Level = 'debug' | 'info' | 'warning' | 'error';

let detailed = /^debug$/i.test(process.env.SIFT_LOG_LEVEL ?? '');

export function setDetail(on: boolean): void {
	detailed = on;
}

let hidePersonal = true;

export function setHidePersonal(on: boolean): void {
	hidePersonal = on;
}

export function isHidingPersonal(): boolean {
	return hidePersonal;
}

export function isDetailed(): boolean {
	return detailed;
}

const MOST_BYTES = 2 * 1024 * 1024;

export const REDACTED = '[redacted]';

const HOME_SEGMENTS: readonly [RegExp, string][] = [
	[/(?<![\w/])(\/home\/)([^/\s"',;]+)/gi, '$1'],
	[/(?<![\w/])(\/Users\/)([^/\s"',;]+)/gi, '$1'],
	[/(?<![\w:\\])([A-Za-z]:\\\\Users\\\\)([^\\\s"',;]+)/gi, '$1'],
	[/(?<![\w:\\])([A-Za-z]:\\Users\\)([^\\\s"',;]+)/gi, '$1']
];

const URL_USERINFO = /\b([a-z][a-z0-9+.-]{0,31}):\/\/([^/\s:@]+):([^/\s@]+)@/gi;

const SECRET_KEY_PARTS = ['cookie', 'token', 'secret', 'password', 'passwd', 'auth', 'credential'];

function secretKey(key: string): boolean {
	const lowered = key.toLowerCase();
	return SECRET_KEY_PARTS.some((part) => lowered.includes(part));
}

export function scrub(value: string): string {
	let out = value.replace(URL_USERINFO, `$1://$2:${REDACTED}@`);
	if (!hidePersonal) return out;
	for (const [pattern, keep] of HOME_SEGMENTS) out = out.replace(pattern, `${keep}${REDACTED}`);
	return out;
}

function clean(fields: Fields): Fields {
	const out: Fields = {};
	for (const [key, value] of Object.entries(fields)) {
		if (value === undefined) continue;
		if (secretKey(key)) {
			out[key] = REDACTED;
			continue;
		}
		out[key] = typeof value === 'string' ? scrub(value) : value;
	}
	return out;
}

export function record(level: Level, event: string, fields: Fields = {}): string {
	return `${JSON.stringify({
		...clean(fields),
		event: scrub(event),
		level,
		timestamp: new Date().toISOString()
	})}\n`;
}

let written: number | null = null;

let file: string | null = null;

function target(): string {
	if (file === null) file = shellLogFile();
	return file;
}

export function logTo(where: string | null): void {
	file = where;
	written = null;
}

function rollIfFull(at: string, adding: number): void {
	if (written === null) {
		try {
			written = fs.statSync(at).size;
		} catch {
			written = 0;
		}
	}
	if (written + adding <= MOST_BYTES) return;
	const previous = `${at}.1`;
	try {
		fs.rmSync(previous, { force: true });
		fs.renameSync(at, previous);
	} catch {}
	written = 0;
}

function write(level: Level, event: string, fields: Fields): void {
	try {
		const line = record(level, event, fields);
		const at = target();
		const bytes = Buffer.byteLength(line);
		rollIfFull(at, bytes);
		fs.mkdirSync(path.dirname(at), { recursive: true });
		fs.appendFileSync(at, line);
		written = (written ?? 0) + bytes;
	} catch {}
}

export const log = {
	debug: (event: string, fields: Fields = {}) => {
		if (detailed) write('debug', event, fields);
	},
	info: (event: string, fields: Fields = {}) => write('info', event, fields),
	warning: (event: string, fields: Fields = {}) => write('warning', event, fields),
	error: (event: string, fields: Fields = {}) => write('error', event, fields),
	where: (): string => target()
};

export function linesAsked(asked: unknown): number {
	const wanted =
		typeof asked === 'number'
			? asked
			: typeof asked === 'string' && asked.trim() !== ''
				? Number(asked)
				: Number.NaN;
	if (!Number.isFinite(wanted)) return 200;
	return Math.min(Math.max(Math.trunc(wanted), 1), 2000);
}

export function tail(lines: number): {
	lines: string[];
	path: string;
	size: number;
	present: boolean;
} {
	const at = target();
	try {
		const size = fs.statSync(at).size;
		const text = fs.readFileSync(at, 'utf8');
		const all = text.split('\n').filter((one) => one.trim() !== '');
		return { lines: all.slice(-lines), path: at, size, present: true };
	} catch {
		return { lines: [], path: at, size: 0, present: false };
	}
}
