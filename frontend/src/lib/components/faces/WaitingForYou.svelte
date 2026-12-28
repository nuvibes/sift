<script lang="ts" module>
	import { api } from '$lib/api/client';
	import { isFinished } from '$lib/jobs/queue.svelte';
	import type { JobsPage } from '$lib/jobs/family';
	import { thing, type ToastWords } from '$lib/components/common/toast-pieces';
	import { counted } from '$lib/entity/entity-counts';
	import { SvelteSet } from 'svelte/reactivity';

	const WATCH_EVERY = 2000;

	/*
	 * People whose Yes queued a re-match, so their card and page mark it until the queue holds
	 * none.
	 */
	class Rematching {
		readonly people = new SvelteSet<string>();
		#watching = false;

		after(personId: string): void {
			this.people.add(personId);
			if (!this.#watching) void this.#watch();
		}

		async #watch(): Promise<void> {
			this.#watching = true;
			try {
				while (this.people.size > 0) {
					await new Promise((done) => setTimeout(done, WATCH_EVERY));
					if (this.people.size > 0 && !(await stillMatching())) this.people.clear();
				}
			} finally {
				this.#watching = false;
			}
		}
	}

	/* A queue that cannot be read is not matching: a mark that never goes is worse than none. Nor
	 * is a task somebody paused, which waits until Resume however long that is. */
	async function stillMatching(): Promise<boolean> {
		return stillRunning([FACE_AGREE, 'face_rematch']);
	}

	async function stillRunning(types: readonly string[]): Promise<boolean> {
		try {
			for (const type of types) {
				const page = await api.get<JobsPage>('/jobs', { query: { type, limit: 5 } });
				if (page.jobs.some((one) => !isFinished(one.state) && one.state !== 'paused')) return true;
			}
			return false;
		} catch {
			return false;
		}
	}

	export const rematching = new Rematching();

	/** The task a long Yes to one person's proposals runs as. */
	export const FACE_AGREE = 'face_agree';

	/** The task a long No over one person's faces runs as. */
	export const FACE_REFUSE = 'face_refuse';

	/* Follow a task to its end: `tick` every two seconds while one of these types runs and once
	 * after. A `tick` answering false stops the watch, for a screen that has gone. */
	export async function untilTasksEnd(
		types: readonly string[],
		tick: () => boolean | Promise<boolean>
	): Promise<void> {
		for (;;) {
			await new Promise((done) => setTimeout(done, WATCH_EVERY));
			const running = await stillRunning(types);
			if (!(await tick()) || !running) return;
		}
	}

	export function facesSaid(count: number): string {
		return count === 1 ? '1 face' : `${count.toLocaleString()} faces`;
	}

	/** What a long Yes has started on, which the Task Queue shows until it ends. */
	export function agreeingWith(faces: number): string {
		return `Confirming ${facesSaid(faces)}`;
	}

	/** What a Yes over somebody's faces did: how many are theirs now, the person linked, and how
	 * many more of the same groups it asks about. */
	export function agreedWith(
		answer: { changed: number; offered: number },
		personId: string,
		name: string | null | undefined
	): ToastWords {
		return [
			answer.changed === 1 ? 'One face is ' : `${counted(answer.changed)} faces are `,
			name ? thing('person', personId, name) : 'named',
			answer.offered > 0 ? `. ${counted(answer.offered)} more were suggested.` : ''
		];
	}

	/** What a No over somebody's faces did, matched or only asked about, the person linked. */
	export function markedAsNot(
		count: number,
		personId: string,
		name: string | null | undefined
	): ToastWords {
		return [
			`${facesSaid(count)} marked as not `,
			name ? thing('person', personId, name) : 'this person'
		];
	}

	/** What a long No has started on, which the Task Queue shows until it ends. */
	export function markingAsNot(
		count: number,
		personId: string,
		name: string | null | undefined
	): ToastWords {
		return [
			`Marking ${facesSaid(count)} as not `,
			name ? thing('person', personId, name) : 'this person'
		];
	}

	export function matchingSaid(name: string | null | undefined): string {
		const first = name?.trim().split(/\s+/)[0];
		return `Sift is matching the rest of the library against ${first ? `${first}'s` : 'their'} face`;
	}
</script>

<script lang="ts">
	/*
	 * What Sift knows of one face, as two counts: recognized as them, whoever gave the name, and
	 * awaiting your input; then the files a folder filed whose face waits unnamed. Counts and ways
	 * in, one smallest page asked once; a zero is absent.
	 */
	import type { components } from '$lib/api/schema';
	import { identifiedForPerson } from '$lib/people/faces.svelte';
	import { primedOr, readingAbout } from '$lib/entity/subject.svelte';
	import { Spinner, Tooltip } from '$lib/components/common';

	interface Props {
		personId: string;
		/** Whose faces, said in the tooltips; absent, the pronoun. */
		name?: string;
		refresh?: number;
		help?: string;
	}

	let { personId, name, refresh = 0, help }: Props = $props();

	const whom = $derived(name?.trim() || 'them');
	const asWhom = $derived(name?.trim().split(/\s+/)[0] || 'them');
	const namedTip = $derived(
		`Open the faces named as ${whom}, and clear the name from any that are wrong.`
	);
	const waitingTip = $derived(`Faces Sift thinks may be ${whom}, awaiting your input.`);

	const ONE = { limit: 1, offset: 0 };

	type Counts = Pick<components['schemas']['AppearancePage'], 'waiting' | 'unnamed_from_folder'> & {
		named: number;
	};

	const NOTHING: Counts = { named: 0, waiting: 0, unnamed_from_folder: 0 };

	/* Kept on screen while re-read (`readingAbout`). */
	const counts = readingAbout<Counts>(
		() => personId,
		async (id) => {
			// Over everything this viewer may see; `total` is not one of them.
			const answer = await primedOr('identified', id, () => identifiedForPerson(id, ONE));
			return {
				named: answer.confirmed + answer.matched,
				waiting: answer.waiting,
				unnamed_from_folder: answer.unnamed_from_folder ?? 0
			};
		},
		NOTHING,
		() => refresh
	);

	const found = $derived(counts.value);

	/* Both go to THIS person's review screen, never the wall of everybody. */
	const named = $derived(`/organize/known-people/${encodeURIComponent(personId)}?show=named`);
	const toCheck = $derived(`/organize/known-people/${encodeURIComponent(personId)}?show=suggested`);
	/* Neither reaches these faces, so the Files wall filtered to them. */
	const unnamed = $derived(`/browse?${new URLSearchParams({ unnamed_face: personId })}`);
	const unnamedTip = $derived(
		`Files Sift added to ${whom} because of their folder, with a face nobody has named yet.`
	);

	const anything = $derived(found.named > 0 || found.waiting > 0 || found.unnamed_from_folder > 0);
</script>

{#if anything}
	<div class="counts">
		{#if rematching.people.has(personId)}
			<p class="one working">
				<Tooltip label={matchingSaid(name)} placement="bottom">
					<Spinner size={12} label={matchingSaid(name)} />
				</Tooltip>
			</p>
		{/if}
		{#if found.named > 0}
			<p class="one">
				<Tooltip label={namedTip} placement="bottom">
					<a class="number" href={named}>{facesSaid(found.named)} recognized as {asWhom}</a>
				</Tooltip>
			</p>
		{/if}
		{#if found.waiting > 0}
			<!-- The one that asks something, with its action on the right. -->
			<div class="asks">
				<div class="row">
					<span class="words">
						<Tooltip label={waitingTip} placement="bottom">
							<!-- The singular is its own sentence; the words are the way in. -->
							<a class="number" href={toCheck}>
								{found.waiting === 1
									? '1 face awaiting your input'
									: `${found.waiting.toLocaleString()} faces awaiting your input`}
							</a>
						</Tooltip>
					</span>
				</div>
				{#if help}
					<p class="help">{help}</p>
				{/if}
			</div>
		{/if}
		{#if found.unnamed_from_folder > 0}
			<p class="one">
				<Tooltip label={unnamedTip} placement="bottom">
					<a class="number" href={unnamed}>
						{found.unnamed_from_folder === 1
							? '1 file from a folder has a face with no name yet'
							: `${found.unnamed_from_folder.toLocaleString()} files from a folder have a face with no name yet`}
					</a>
				</Tooltip>
			</p>
		{/if}
	</div>
{/if}

<style>
	/* The readings in the cover's column. */
	.counts {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.one {
		display: flex;
		margin: 0;
		min-inline-size: 0;
	}

	.working {
		color: var(--sift-ink-3);
	}

	/* Tabular, so stacked numbers line up. */
	.number {
		font: var(--text-body);
		font-variant-numeric: tabular-nums;
	}

	.asks {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.words {
		display: flex;
		min-inline-size: 0;
	}

	.row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-2);
	}

	/* On a phone the words take the line and Open stands under them. */
	@media (max-width: 767px) {
		.row {
			flex-wrap: wrap;
			justify-content: flex-end;
		}

		/* The words' box, or end-packing slides them off the start edge. */
		.words {
			flex-basis: 100%;
		}
	}

	.help {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
