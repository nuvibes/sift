// SPDX-License-Identifier: AGPL-3.0-or-later
/* LIVE: followed by lib/library/MoveRules.svelte (load on the settings bell, which a rule's change and every run of its moves ring) */
/* Where a folder's files go once Sift has finished with them: the rules, as the Folders pane
 * lists and sets them. Admin only; the server answers a guest at the door. */

import { api, ApiError } from '$lib/api/client';
import type { components } from '$lib/api/schema';

/** One folder's rule, both folders as the computer running Sift names them. */
type MoveRule = components['schemas']['MoveRuleView'];
export type Timing = MoveRule['timing'];

export const MOVE_COPY = {
	heading: 'Move finished files',
	help: "Move files to another folder once Sift finishes importing them, so one folder holds only what's new.",
	held: "Sift can't hold back files another program writes into the folder, so each one moves as soon as Sift finishes with it. An archive moves as one file, after Sift finishes every picture in it.",
	kept: 'Sift removes a folder inside the original folder once every file in it has moved, and the original folder stays.',
	shared:
		'Anyone you shared the original folder with keeps seeing the files only if you share the new folder with them too.',
	add: 'Add a rule',
	addHelp: 'Pick a folder in your library, then the folder its finished files go to.',
	from: 'Move files from',
	fromHelp: 'A library folder or any folder inside one.',
	to: 'Move files to',
	toHelp: 'Any folder in your library, on any drive. The folders below stay as they are.',
	next: 'Next',
	back: 'Back to the original folder',
	save: 'Save',
	addWithout: 'Add without a rule',
	addWith: 'Add with this rule',
	addTarget: 'Add as a library folder',
	when: 'When',
	timings: [
		{ value: 'finished', label: 'As files finish' },
		{ value: 'pressed', label: 'Only when you ask' }
	] as { value: Timing; label: string }[],
	checked: 'Check each copy before removing the original',
	checkedHelp:
		'Read each copy back and compare it with the original, so a damaged copy never replaces a good file.',
	checkedMore:
		"When this check is off, Sift checks only each copy's size and its first and last 4 MB. Damage in the middle of a large file isn't caught.",
	unchecked: 'copies not checked',
	gone: 'A folder no longer in your library',
	goneFrom: "Nothing moves, because the folder to move files from isn't in your library.",
	goneTo: "Nothing moves, because the folder to move files to isn't in your library.",
	goneBoth: 'Nothing moves, because neither folder is in your library.',
	toward: (target: string) => `To ${target}`,
	asTheyFinish: 'as files finish',
	onlyPressed: 'only when you ask',
	moveNow: 'Move now',
	moveAll: 'Move all now',
	remove: 'Remove',
	queued: 'Moving finished files. You can follow the move under Settings > Tasks and Activity.',
	none: 'No rules yet.',
	failed: "Sift couldn't read your rules for moving files."
};

/** Whether a folder of the rule has left the library. One added again is another folder to a rule,
 * so the rule never moves a file again. */
export function ruleGone(rule: MoveRule): boolean {
	return !rule.path || !rule.target_path;
}

/** The line under a rule's name: where its files go and when, or why they go nowhere. */
export function ruleHelp(rule: MoveRule): string {
	if (!rule.path && !rule.target_path) return MOVE_COPY.goneBoth;
	if (!rule.path) return `${MOVE_COPY.toward(rule.target_path)}. ${MOVE_COPY.goneFrom}`;
	if (!rule.target_path) return MOVE_COPY.goneTo;
	const when = rule.timing === 'finished' ? MOVE_COPY.asTheyFinish : MOVE_COPY.onlyPressed;
	const checked = rule.checked === false ? `, ${MOVE_COPY.unchecked}` : '';
	return `${MOVE_COPY.toward(rule.target_path)}, ${when}${checked}.`;
}

function refusal(error: unknown): string {
	return error instanceof ApiError ? (error.detail ?? error.message) : MOVE_COPY.failed;
}

export class MoveRules {
	rules = $state<MoveRule[]>([]);
	loaded = $state(false);
	failed = $state<string | null>(null);
	busy = $state(false);
	/** The last save was refused because the folder to move to isn't in the library yet. */
	targetOutside = $state(false);

	async load(): Promise<void> {
		try {
			this.rules = (await api.get<components['schemas']['MoveRules']>('/organize/rules')).rules;
			this.failed = null;
		} catch (error) {
			this.failed = refusal(error);
		} finally {
			this.loaded = true;
		}
	}

	/** Give a folder its rule, or change the one it has; the sentence that refused it, or null. */
	async put(
		folderPath: string,
		targetPath: string,
		timing: Timing,
		checked = true
	): Promise<string | null> {
		this.busy = true;
		this.targetOutside = false;
		try {
			await api.put<MoveRule>('/organize/rules', {
				body: { folder_path: folderPath, target_path: targetPath, timing, checked }
			});
			await this.load();
			return null;
		} catch (error) {
			this.targetOutside = error instanceof ApiError && error.field === 'target_path';
			return refusal(error);
		} finally {
			this.busy = false;
		}
	}

	/** Add the folder to move to as a library folder, the way Folders adds one, then save. */
	async addTargetAndPut(
		folderPath: string,
		targetPath: string,
		timing: Timing,
		checked = true
	): Promise<string | null> {
		this.busy = true;
		try {
			await api.post('/library/roots', { body: { abs_path: targetPath, scan: true } });
		} catch (error) {
			this.busy = false;
			return refusal(error);
		}
		return await this.put(folderPath, targetPath, timing, checked);
	}

	async remove(id: string): Promise<string | null> {
		try {
			await api.del<void>(`/organize/rules/${id}`);
			await this.load();
			return null;
		} catch (error) {
			return refusal(error);
		}
	}

	/** Move finished files now: one rule's, or every rule's. */
	async moveNow(id?: string): Promise<string | null> {
		try {
			await api.post<components['schemas']['MoveNowDone']>('/organize/rules/move', {
				query: id ? { rule_id: id } : {}
			});
			return null;
		} catch (error) {
			return refusal(error);
		}
	}
}
