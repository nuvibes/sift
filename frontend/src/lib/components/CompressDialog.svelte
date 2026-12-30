<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import { filesSaid as counted } from '$lib/entity/entity-counts';
	/*
	 * What to compress to, asked before any of it is encoded.
	 *
	 * Two things make this different from the other sheets on the bar, and both come from the same
	 * fact: an encode is minutes of somebody's machine per file, and a selection can be forty of
	 * them.
	 *
	 * **It asks the server before it offers a button.** From a file's running time, picture size and
	 * current weight it is arithmetic to know when a target cannot be met at any quality worth
	 * having, and the honest moment to say so is now, not four minutes in, per file. So changing
	 * the target re-asks, and what comes back is per file rather than a summary: the interesting
	 * cases are the three that will not fit and the one that needs nothing done, and a count cannot
	 * point at them.
	 *
	 * **The warning does not refuse.** It says what about the file makes the target impossible and
	 * offers the smallest one that is reachable, and then there is a box to go ahead regardless.
	 * Unticked, always: the person insisting is the point of it existing.
	 *
	 * There is no choice about where the copy goes and no choice about overwriting, because there
	 * is no overwriting: every run writes a new file beside the original, named for the target so
	 * the two are told apart in a file manager. Nothing here can change that, which is why nothing
	 * here asks about it.
	 */
	import {
		Button,
		Checkbox,
		ConfirmDialog,
		Field,
		Empty,
		NumberInput,
		Panel,
		Pressable,
		Problem,
		Scroller,
		Select
	} from '$lib/components/common';
	import Icon from '$lib/components/Icon.svelte';
	import { letGo } from '$lib/player/let-go';
	import CopiesChoice from '$lib/components/CopiesChoice.svelte';
	import { copiesOf, type FileCopy } from '$lib/organize/copies';
	import {
		preflight as askServer,
		sample as askForSample,
		sampleUrl,
		start as startCompressing,
		waitForSample,
		wholeCopy,
		type FileVerdict,
		type Preflight,
		type Preset
	} from '$lib/library/compress.svelte';
	import { size } from '$lib/library/facts';
	import { thing } from '$lib/components/common/toast-pieces';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import { momentary } from '$lib/tips/greyed';

	interface Props {
		open?: boolean;
		/** The files the verb was pressed over. */
		assetIds: string[];
		/** What the one file is called; the server's answer says where the caller doesn't. */
		name?: string | null;
		/** Called once the work is queued, so the surface can say so and drop its selection. */
		onqueued?: (started: number) => void;
	}

	let { open = $bindable(false), assetIds, name = null, onqueued }: Props = $props();

	/* The named targets, and the one that carries its own number. The names are the server's; the
	   words beside them are this screen's, because the registry does not carry a pretty name. What
	   each name currently MEANS is a setting, which is why no number appears in this list. */
	const PRESETS: { value: Preset; label: string }[] = [
		{ value: 'small', label: 'Small' },
		{ value: 'standard', label: 'Standard' },
		{ value: 'large', label: 'Large' },
		{ value: 'very_large', label: 'Very large' },
		{ value: 'custom', label: 'Custom size' }
	];

	let preset = $state<Preset>('standard');

	/* The chooser hands back a plain string; the request takes one of five. Filtered here rather
	   than cast, so a preset added to the list and forgotten here is caught rather than sent. */
	function choose(value: string): void {
		const known = PRESETS.find((one) => one.value === value);
		if (known) preset = known.value;
	}

	/* One file stored in more than one place is compressed next to the copy chosen; null until
	   asked, so no question goes to the server before the copy is known. */
	let copies = $state<FileCopy[] | null>(null);
	let nextTo = $state<string | null>(null);

	$effect(() => {
		if (!open) return;
		const asked = assetIds.length === 1 ? assetIds[0] : null;
		copies = asked === null ? [] : null;
		nextTo = null;
		if (asked === null) return;
		void copiesOf(asked)
			.then((found) => {
				if (assetIds[0] !== asked) return;
				copies = found;
				nextTo = found.length > 1 ? found[0].location_id : null;
			})
			.catch(() => {
				// The server still refuses a file in two places with no copy named, in its own words.
				if (assetIds[0] === asked) copies = [];
			});
	});

	let customMb = $state(25);
	let compatibility = $state(false);
	let force = $state(false);
	let answer = $state<Preflight | null>(null);
	let asking = $state(false);
	let starting = $state(false);
	let failed = $state<string | null>(null);

	/* The sample: a few seconds encoded exactly as the whole file would be.
	 *
	 * A prediction alone is a guess and a sample alone is slow, which is why there are both: the
	 * number is there the moment the sheet opens, and this is for the moment somebody wants to see
	 * what they are about to commit four minutes a file to.
	 *
	 * Offered for one file only. A sample of forty is a sample of whichever one happened to be
	 * first, presented as though it said something about the other thirty-nine. */
	let sampling = $state(false);
	let sampleAt = $state<string | null>(null);
	let sampleFailed = $state(false);
	let sampleFailure = $state<unknown>(null);
	/* The whole copy's size, off the sample's own. */
	let measured = $state<number | null>(null);

	async function showASample(): Promise<void> {
		sampling = true;
		sampleAt = null;
		[sampleFailed, sampleFailure] = [false, null];
		measured = null;
		try {
			const started = await askForSample(assetIds[0], request);
			const bytes = await waitForSample(started.job_id);
			sampleFailed = bytes === null;
			if (bytes === null) return;
			sampleAt = sampleUrl(started.job_id);
			measured = wholeCopy(bytes, started);
		} catch (error) {
			[sampleFailed, sampleFailure] = [true, error];
		} finally {
			sampling = false;
		}
	}

	/* The question, as asked of the preflight and of the sample. Never forced: both of those are
	   asking what WOULD happen, and the answer to that is the same either way: the flag only
	   decides whether files Sift has said cannot meet the target are skipped when it runs. The one
	   call that runs it puts the switch's own value over the top of this. */
	const request = $derived({
		asset_ids: assetIds,
		preset,
		custom_target_mb: preset === 'custom' ? customMb : null,
		compatibility,
		force: false,
		location_id: nextTo
	});

	/* Counts the questions, so an answer that lands after a newer question is dropped. */
	let turn = 0;

	/* Re-asked whenever the question changes, and only while the sheet is open. */
	$effect(() => {
		if (!open || assetIds.length === 0 || copies === null) return;
		const asked = { ...request };
		const mine = ++turn;
		asking = true;
		failed = null;
		// The sample was of the previous target, so it does not answer the question on screen.
		sampleAt = null;
		sampleFailed = false;
		measured = null;
		void askServer(asked)
			.then((result) => {
				if (mine === turn) answer = result;
			})
			.catch((error: unknown) => {
				if (mine !== turn) return;
				answer = null;
				failed = faultOr(
					error,
					"Sift couldn't work out the result. Change a setting to try again."
				);
			})
			.finally(() => {
				if (mine === turn) asking = false;
			});
	});

	/* A change elsewhere while open (a file gone, a Kept local set) asks the same question again in
	   place: the answer drawn stays until a different one lands. */
	whenChanged(libraryChanges, () => {
		if (!open || assetIds.length === 0 || asking) return;
		const asked = { ...request };
		const mine = ++turn;
		void askServer(asked)
			.then((result) => {
				if (open && mine === turn && JSON.stringify(result) !== JSON.stringify(answer))
					answer = result;
			})
			.catch(() => {
				// The answer as drawn stays.
			});
	});

	/* Reset every time it opens. A sheet that remembers "go ahead anyway" from last time is how
	   somebody forces forty files meaning to force one. */
	$effect(() => {
		if (open) force = false;
	});

	const eligible = $derived(answer?.eligible_count ?? 0);
	const unreachable = $derived(answer?.unreachable_count ?? 0);
	const nothingToDo = $derived(answer?.copy_only_count ?? 0);
	/* The files left out, by why: the same sentence once, however many it is about. */
	const blocked = $derived.by(() => {
		const by: Record<string, FileVerdict[]> = {};
		for (const file of answer?.files ?? [])
			if (file.skip_reason) (by[file.skip_reason] ??= []).push(file);
		return Object.entries(by).sort(([, one], [, other]) => other.length - one.length);
	});

	/* How many files pressing the button actually encodes, which is not how many were selected and
	   is not how many are eligible either.
	 *
	 * A file that already meets the target is eligible and is still not going to be touched: the
	 * server skips it rather than spending four minutes making it worse, so counting it here puts
	 * a number on the button that the toast afterwards contradicts. Unreachable files come off too
	 * unless somebody has ticked the box that says go ahead regardless. The two sets never overlap:
	 * a file that already fits is by definition one the target was reached for. */
	const willRun = $derived(eligible - nothingToDo - (force ? 0 : unreachable));
	const ready = $derived(!asking && willRun > 0);
	/* No answer yet, the wait for the file's copies included. */
	const working = $derived(answer === null && failed === null);

	/* The files each line below is about: one is named, several are counted and listed. */
	const acted = $derived(answer?.files.filter((file) => !file.skip_reason) ?? []);
	const small = $derived(acted.filter((file) => file.copy_only));
	const resounded = $derived(acted.filter((file) => file.converts_audio));
	const refused = $derived(acted.filter((file) => !file.reachable));
	const unsure = $derived(acted.filter((file) => file.estimate_unsure));
	const target = $derived(size(answer?.target_bytes) ?? 'the size you chose');
	/* What the measured size is over, the original before the target. */
	const overshoot = $derived.by(() => {
		const original = answer?.files[0]?.original_bytes;
		if (measured === null) return '';
		if (original && measured > original) return `, larger than the original's ${size(original)}`;
		return measured > (answer?.target_bytes ?? Infinity) ? `, over ${target}` : '';
	});
	const one = $derived(assetIds.length === 1 ? (name ?? answer?.files[0]?.filename) : null);

	function said(files: readonly FileVerdict[]): string {
		return (files.length === 1 && files[0].filename) || counted(files.length);
	}

	async function confirm(): Promise<void> {
		starting = true;
		const going = acted.filter((file) => !file.copy_only && (file.reachable || force));
		try {
			const result = await startCompressing({ ...request, force });
			const [first] = going;
			if (result.unsent > 0)
				toasts.show(`Sift couldn't start compressing ${counted(result.unsent)}`, {
					tone: 'error',
					failure: result.failure
				});
			toasts.show(
				result.started === 0
					? 'There was nothing to compress, so no task started'
					: result.started === 1 && going.length === 1 && first.filename
						? ['Compressing ', thing('asset', first.asset_id, first.filename), ' in the background']
						: `Compressing ${counted(result.started)} in the background`
			);
			onqueued?.(result.started);
		} catch (error) {
			toasts.show("Sift couldn't start compressing", { tone: 'error', failure: error });
		} finally {
			starting = false;
		}
	}
</script>

<ConfirmDialog
	bind:open
	title="Compress {one ?? counted(assetIds.length)}?"
	consequence={(copies?.length ?? 0) > 1
		? "Get a smaller copy that's easier to share. Sift saves the smaller copy in the same folder as the copy you choose, and your originals don't change."
		: "Get smaller copies that are easier to share. Sift saves each copy in the same folder as its original, and your originals don't change."}
	confirmLabel={starting
		? 'Starting\u2026'
		: working
			? 'Checking\u2026'
			: willRun === 0
				? 'Nothing to compress'
				: `Compress ${counted(willRun)}`}
	confirmDisabled={!ready || starting}
	destructive={false}
	onconfirm={() => void confirm()}
>
	{#snippet extra()}
		<div class="panel">
			<CopiesChoice copies={copies ?? []} bind:value={nextTo} label="Which copy to compress" />

			<Field label="Target size">
				{#snippet control({ id, describedBy })}
					<Select {id} {describedBy} value={preset} options={PRESETS} onValueChange={choose} />
				{/snippet}
			</Field>

			{#if preset === 'custom'}
				<Field label="Megabytes" help="Choose the largest size each copy may be.">
					{#snippet control({ id, describedBy })}
						<!-- `NumberInput`, not a bare `type="number"`: that draws the operating system's
						     own stepper arrows, in its look, at a size the page has no say over. -->
						<NumberInput
							{id}
							{describedBy}
							value={customMb}
							min={1}
							unit="MB"
							onchange={(next) => (customMb = next)}
						/>
					{/snippet}
				</Field>
			{/if}

			<!-- The whole row is the control: a 16-pixel box beside two lines of text is a thing to
			     aim at rather than press. So `Checkbox` is drawn here as a mark (a picture of the
			     state, hidden from a screen reader) inside the row that really is the button, and
			     the words name it once. -->
			<Pressable
				class="tick"
				feedback="wash"
				radius="md"
				aria-pressed={compatibility}
				onclick={() => (compatibility = !compatibility)}
			>
				<Checkbox state={compatibility ? 'on' : 'off'} mark />
				<span>
					<strong>Play on any device</strong>
					<small>
						Save each copy in a format every device plays. A file already in that format is only
						repackaged, which is quick and loses no quality.
					</small>
				</span>
			</Pressable>

			{#if assetIds.length === 1 && !asking && answer && willRun > 0}
				<div class="sample">
					<Button onclick={() => void showASample()} disabled={momentary(sampling)}>
						{sampling ? 'Creating\u2026' : 'Show a few seconds'}
					</Button>
					{#if sampleAt}
						<!-- svelte-ignore a11y_media_has_caption -->
						<video src={sampleAt} controls autoplay muted {@attach letGo}></video>
					{:else if sampleFailed}
						<Problem failure={sampleFailure} message="Sift couldn't create the sample." />
					{/if}
				</div>
			{/if}

			{#if asking || working}
				<Empty scope="block" busy>Working out the result</Empty>
			{:else if failed}
				<!-- A failure, so `Problem`: the one line a screen shows when something went wrong,
				     announced once wherever it is drawn, and a different object from the caution
				     box below. -->
				<Problem message={failed} />
			{:else if answer}
				{#if small.length > 0}
					<div class="quiet capped-list">
						<p>
							{said(small)}
							{small.length === 1 ? 'is' : 'are'} already {target} or smaller, so there's nothing to compress.
						</p>
						{@render each(small)}
					</div>
				{/if}

				{#if resounded.length > 0}
					<div class="quiet capped-list">
						<p>
							The sound in {said(resounded)} doesn't work in the new format, so Sift converts the sound.
							{#if acted.length > resounded.length}Other files keep their sound as it is.{/if}
						</p>
						{@render each(resounded)}
					</div>
				{/if}

				{#if unreachable > 0}
					<!-- The box is `Panel`'s caution tone, and the sentence keeps the announcement:
					     this arrives on its own when the estimate lands, so somebody who cannot see it
					     has to be told. The ROLE is on the sentence rather than on the box, because
					     what is announced is the sentence: a region role on the panel would have a
					     screen reader read the list of files out with it. -->
					<Panel tone="caution" gap="sm">
						<div class="advisory">
							<p role="alert">
								<Icon name="warning" />
								<strong>{said(refused)} can't be compressed to {target}.</strong>
							</p>
							<Scroller>
								<ul>
									{#each refused as file (file.asset_id)}
										<li>{file.reason}</li>
									{/each}
								</ul>
							</Scroller>
							{#if answer.suggested_target_bytes && refused.length > 1}
								<p>
									The smallest size every file can reach is about {size(
										answer.suggested_target_bytes
									)}.
								</p>
							{/if}
							<!-- The row is the control, for the reason given at the first tick above. -->
							<Pressable
								class="tick"
								feedback="wash"
								radius="md"
								aria-pressed={force}
								onclick={() => (force = !force)}
							>
								<Checkbox state={force ? 'on' : 'off'} mark />
								<span>Compress anyway, as small as Sift can make each file</span>
							</Pressable>
						</div>
					</Panel>
				{/if}

				{#each blocked as [reason, files] (reason)}
					<div class="quiet capped-list">
						<p>{(assetIds.length === 1 && name) || said(files)} will be skipped. {reason}</p>
						{@render each(files.filter((file) => file.filename))}
					</div>
				{/each}

				{#if willRun > 0}
					<p class="quiet">
						{#if measured !== null && one}
							Measured on the few seconds shown, the copy of {one} is about {size(
								measured
							)}{overshoot}.
						{:else if answer.files.length === 1 && answer.files[0].predicted_bytes}
							About {size(answer.files[0].predicted_bytes)}, estimated before compressing.
						{:else}
							{said(acted.filter((file) => !file.copy_only && (file.reachable || force)))} will be compressed.
						{/if}
					</p>
				{/if}

				{#if unsure.length > 0 && measured === null}
					<div class="quiet capped-list">
						<p>
							{#if unsure.length === 1}
								{said(unsure)} uses more data for each frame than Sift's highest quality does, so the
								copy can come out larger than {target}.
								{#if assetIds.length === 1}To measure the copy first, press Show a few seconds.{/if}
							{:else}
								{said(unsure)} use more data for each frame than Sift's highest quality does, so the copies
								can come out larger than {target}.
							{/if}
						</p>
						{@render each(unsure)}
					</div>
				{/if}
			{/if}
		</div>
	{/snippet}
</ConfirmDialog>

<!-- Which files a count stands for; one is named in its sentence. -->
{#snippet each(files: readonly FileVerdict[])}
	{#if files.length > 1}
		<Scroller>
			<ul>
				{#each files as file (file.asset_id)}<li>{file.filename ?? 'A file'}</li>{/each}
			</ul>
		</Scroller>
	{/if}
{/snippet}

<style>
	.panel {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin-block-end: var(--space-5);
	}

	/* `:global`, because the class is handed to `Pressable` and lands on its element. From `.panel`,
	   so it reaches this sheet's rows and no other file's `.tick` (a chart's axis label is one), and
	   so it outranks `Pressable`'s own `display: block`. */
	.panel :global(.tick) {
		display: flex;
		gap: var(--space-2);
		align-items: flex-start;
		inline-size: 100%;
		/* The focus ring is drawn inside the edge, so the box and the words stand clear of it. */
		padding: var(--space-2) var(--space-3);
		text-align: start;
	}

	.panel :global(.tick small) {
		display: block;
		color: var(--sift-ink-2);
	}

	.sample {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.sample video {
		width: 100%;
		max-height: 14rem;
		border-radius: var(--radius-lg);
		background: var(--sift-surface-3);
	}

	/* What is inside the caution panel, and nothing about the panel itself: the ground, the edge,
	   the corner and the inset are `Panel tone="caution"`'s. This is the column the parts stand
	   in and the size they are read at. */
	.advisory {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		font: var(--text-body-sm);
	}

	/* The cap belongs on the box that SCROLLS, not on the list inside it: a list told it may not
	   grow simply clips, and the shared region has no height to be bounded by. Named for what it
	   does rather than left on `.quiet`, whose ink and face are the utility's. */
	.capped-list :global(.scroll-root) {
		max-block-size: 12rem;
	}

	ul {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin: 0;
		padding-left: var(--space-5);
	}

	li {
		display: flex;
		flex-direction: column;
	}
</style>
