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
	heading: 'Move finished files to another storage location',
	help: 'Sift imports and processes files much quicker from fast storage devices like Solid State Drives (SSDs). You can download to a small, fast drive first. Sift then moves the files to a larger or slower drive after it finishes importing and processing them.',
	held: 'Each file moves as soon as Sift is done importing and processing it. A .zip file moves as one file after Sift finishes every picture inside it.',
	kept: 'Sift deletes an empty subfolder after all of its files move, but keeps the origin folder.',
	shared:
		'Anyone you shared the origin folder with only keeps seeing the files if you share the new destination folder with them too.',
	add: 'Add a rule',
	addHelp:
		'Choose an origin folder in your library, then a destination folder its files move to after Sift imports and processes them.',
	from: 'Origin folder',
	fromHelp: 'Any library folder, or a folder inside one.',
	to: 'Destination folder',
	toHelp: 'Any folder in your library, on any drive.',
	next: 'Next',
	back: 'Back to the origin folder',
	save: 'Save',
	addWithout: 'Add without a rule',
	addWith: 'Add with this rule',
	addTarget: 'Add as a library folder',
	when: 'When',
	timings: [
		{ value: 'finished', label: 'As files finish' },
		{ value: 'pressed', label: 'Only when you start the move' }
	] as { value: Timing; label: string }[],
	checked: 'Check each copy before removing the original',
	checkedHelp:
		"Files can potentially be damaged while they're being copied to another drive or NAS. Sift compares each copy with the original before deleting the original. Moving files takes longer with this on.",
	checkedMore:
		"If you turn this off, Sift only checks each copy's size and its first and last 4 MB, so it can miss damage in the middle of a large file.",
	unchecked: 'copies not checked',
	gone: 'A folder no longer in your library',
	goneFrom: "Sift can't move files, because the origin folder isn't in your library.",
	goneTo: "Sift can't move files, because the destination folder isn't in your library.",
	goneBoth: "Sift can't move files, because these folders aren't in your library.",
	toward: (target: string) => `To ${target}`,
	asTheyFinish: 'as files finish',
	onlyPressed: 'only when you start the move',
	moveNow: 'Move now',
	moveAll: 'Move all now',
	remove: 'Remove',
	queued: 'Moving finished files. You can follow it in Settings > Tasks and Activity.',
	none: 'No rules yet.',
	failed: "Sift couldn't load your rules."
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
