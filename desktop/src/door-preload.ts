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
	/* Whether the press is held while the server starts, and which of the start's words say so. */
	let held = false;
	let start: 'starting' | 'libraryCheck' = 'starting';
	const field = (id: string): HTMLInputElement | null =>
		doc.getElementById(id) as HTMLInputElement | null;

	/* The words come from the page (`data-action`, `data-starting`, `data-library-check`), never
	   from here. */
	function button(words: 'action' | 'starting' | 'libraryCheck', on: boolean): void {
		const press = doc.getElementById('door-action');
		if (press === null) return;
		press.textContent = press.dataset[words] ?? press.textContent;
		if (on) press.setAttribute('aria-busy', 'true');
		else press.removeAttribute('aria-busy');
	}

	ipc.on(DOOR_STATE, (_event, state) => {
		held = state === 'starting';
		if (busy) button(held ? start : 'action', true);
	});

	/* The start's own words, on the plain starting door and on a held press alike. */
	ipc.on(DOOR_START, (_event, state) => {
		start = state === 'library-check' ? 'libraryCheck' : 'starting';
		const said = doc.getElementById('door-starting');
		if (said !== null) said.textContent = said.dataset[start] ?? said.textContent;
		if (busy && held) button(start, true);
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
				held = false;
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
