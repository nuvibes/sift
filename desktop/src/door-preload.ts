// SPDX-License-Identifier: AGPL-3.0-or-later
/* The door's one behaviour: the press (`door.ts` draws the page). The fields belong to the page and
 * are never written here, so what was typed stays where it was however long the server takes.
 * This file imports nothing but `electron`: a sandboxed preload can require nothing else. */

import { ipcRenderer } from 'electron';

/* Written out from `door.ts`, which this file cannot import. */
const DOOR_SIGN_IN = 'sift:doorSignIn';
const DOOR_STATE = 'sift:doorState';
const DOOR_START = 'sift:doorStart';

/** What of `ipcRenderer` the door uses. */
export interface DoorIpc {
	invoke(channel: string, ...args: unknown[]): Promise<unknown>;
	on(channel: string, listener: (event: unknown, ...args: unknown[]) => void): void;
}

/** Wire the press. Called before the page is parsed: the listener is on the document itself, so
 *  a press is heard from the first moment a field can be drawn. */
export function wireDoor(doc: Document, ipc: DoorIpc): void {
	let busy = false;
	const field = (id: string): HTMLInputElement | null =>
		doc.getElementById(id) as HTMLInputElement | null;

	/* The words come from the page (`data-action`, `data-starting`, `data-library-check`) and the
	   shell, never from here. */
	function button(words: 'action' | 'starting', on: boolean): void {
		const press = doc.getElementById('door-action');
		if (press === null) return;
		press.textContent = press.dataset[words] ?? press.textContent;
		if (on) press.setAttribute('aria-busy', 'true');
		else press.removeAttribute('aria-busy');
	}

	ipc.on(DOOR_STATE, (_event, state) => {
		if (busy) button(state === 'starting' ? 'starting' : 'action', true);
	});

	/* What the start itself is doing: the starting door's one line, and on either door how far the
	   library's check is. A line is written only when it changes, so it is announced once. */
	ipc.on(DOOR_START, (_event, shown) => {
		const checking = typeof shown === 'object' && shown !== null;
		const line = doc.getElementById('door-starting');
		const words = line?.dataset[checking ? 'libraryCheck' : 'starting'];
		if (line !== null && words !== undefined && line.textContent !== words)
			line.textContent = words;
		const block = doc.getElementById('door-check');
		if (block !== null) block.hidden = !checking;
		const far = checking ? (shown as { said?: unknown; percent?: unknown }) : null;
		const said = doc.getElementById('door-check-said');
		if (said !== null) said.textContent = typeof far?.said === 'string' ? far.said : '';
		const bar = doc.getElementById('door-check-bar') as HTMLProgressElement | null;
		if (bar === null) return;
		bar.hidden = typeof far?.percent !== 'number';
		if (typeof far?.percent === 'number') bar.value = far.percent;
	});

	doc.addEventListener(
		'submit',
		(event) => {
			/* Never the page's own send, which would put the pair in an address. */
			event.preventDefault();
			if (busy) return;
			const username = field('door-username')?.value ?? '';
			const password = field('door-password')?.value ?? '';
			if (username === '' || password === '') return;
			/* Sent only once the server has asked for it, which is when its row is shown. */
			const row = doc.getElementById('door-code-row');
			const asked = row !== null && !row.hidden;
			const code = asked ? (field('door-code')?.value ?? '').trim() : '';
			if (asked && code === '') return;
			const problem = doc.getElementById('door-problem');
			busy = true;
			if (problem !== null) problem.textContent = '';
			button('action', true);
			const done = (said: string, codeAsked = false): void => {
				busy = false;
				button('action', false);
				if (problem !== null) problem.textContent = said;
				if (codeAsked && row !== null) row.hidden = false;
				field(codeAsked ? 'door-code' : 'door-password')?.focus();
			};
			const sent = asked ? [username, password, code] : [username, password];
			ipc.invoke(DOOR_SIGN_IN, ...sent).then(
				(answer) => {
					const told = answer as { ok?: unknown; problem?: unknown; code?: unknown } | null;
					/* Signed in: the library loads over this page, which stays busy until then. */
					if (told?.ok === true) return;
					done(typeof told?.problem === 'string' ? told.problem : '', told?.code === true);
				},
				() => done('')
			);
		},
		true
	);
}

if (typeof document !== 'undefined') wireDoor(document, ipcRenderer);
