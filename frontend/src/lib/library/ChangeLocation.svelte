<script lang="ts">
	/* Change location: library folders pointed at a copy of their files elsewhere, after a check
	   of the new location. The folders under the old one change together or not at all. */

	import {
		Button,
		Checkbox,
		Field,
		HistorySentence,
		Note,
		Problem,
		ProgressBar,
		Select,
		Hint
	} from '$lib/components/common';
	import Modal from '$lib/components/common/Modal.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import PathText from '$lib/components/PathText.svelte';
	import FolderSheet from './FolderSheet.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { libraryChanges } from '$lib/library/changes.svelte';
	import { pieceOf, type ToastPiece } from '$lib/components/common/toast-pieces';
	import type { Library } from './library.svelte';
	import { COPY } from '$lib/settings-ui/Library.search';
	import { ChangeLocation, startsOf, type FolderCheck } from './change-location.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		open?: boolean;
		/** Where the folders are now, as the dialog first offers it. */
		from?: string;
		/** The library folders picked, by id: only these are ticked. None named is all of them. */
		picked?: string[];
		/** The library's folders, so one named here is the way to its files. */
		library?: Pick<Library, 'roots' | 'named'>;
		/** Told once the folders changed, to read the library again. */
		onchanged?: () => void;
	}

	let { open = $bindable(false), from = '', picked = [], library, onchanged }: Props = $props();

	const moving = new ChangeLocation();

	/* Fresh every time it opens: a dialog left half way is not picked up again. */
	$effect(() => {
		if (!open) {
			moving.stop();
			return;
		}
		moving.oldStart = from;
		moving.newStart = '';
		moving.planned = null;
		moving.check = null;
		moving.refusal = null;
		void moving.loadLast();
	});

	/* The old location is one the folders can be named by; the new one is pointed at. */
	const starts = $derived(startsOf(from).map((place) => ({ value: place, label: place })));
	let sheet = $state<FolderSheet>();
	let choosing = $state(false);

	function resultOf(rootId: string): FolderCheck | undefined {
		return moving.check?.folders.find((one) => one.root_id === rootId);
	}

	/* The folders picked hold for the place they were picked in, not for another one above it. */
	function find() {
		void moving.plan(picked.length > 0 && moving.oldStart === from ? picked : undefined);
	}

	function named(rootId: string, name: string): ToastPiece | string {
		return library?.named(rootId, name) ?? name;
	}

	/* The last change is kept as ids alone, so a folder removed since has no name. */
	const lastFolders = $derived(
		(moving.last?.root_ids ?? []).map((id) => {
			const root = library?.roots.find((one) => one.id === id);
			return root ? named(id, root.name) : COPY.removed;
		})
	);

	const running = $derived(moving.check?.state === 'running');

	async function change() {
		const changed = await moving.change();
		if (!changed) return;
		const folders = changed.moved.map((one) => named(one.id, one.name));
		open = false;
		libraryChanges.changed();
		onchanged?.();
		toasts.show([...COPY.changed(folders), `. ${changed.notes.join(' ')}`], { tone: 'success' });
	}
	/* Why Change is greyed: the first thing still to do. */
	const whyNotYet = $derived.by(() => {
		if (moving.ready) return '';
		if (running) return GREYED.checkRunning;
		if (moving.chosen.length === 0) return GREYED.nothingTicked;
		if (moving.check?.state !== 'done') return GREYED.checkFirst;
		if (moving.chosen.some((id) => resultOf(id)?.verdict === 'refused')) return GREYED.oneRefused;
		return moving.someMissing ? GREYED.agreeToMissing : GREYED.checkFirst;
	});
</script>

<Modal bind:open title={COPY.name} description={COPY.lede} sheetClass="change-location">
	{#snippet children({ Cancel })}
		{#if moving.last && moving.planned === null}
			<div class="last">
				<Note>
					<HistorySentence
						pieces={COPY.last(lastFolders, moving.last.from_start, moving.last.to_start).map(
							pieceOf
						)}
					/>
				</Note>
				<Button icon="undo" disabled={momentary(moving.busy)} onclick={() => void moving.undo()}>
					{COPY.undo}
				</Button>
			</div>
		{/if}

		<form
			class="places"
			onsubmit={(event) => {
				event.preventDefault();
				find();
			}}
		>
			<Field label={COPY.oldPlace} help={COPY.oldHelp}>
				{#snippet control({ id, describedBy })}
					<Select
						{id}
						{describedBy}
						value={moving.oldStart}
						options={starts}
						onValueChange={(place: string) => (moving.oldStart = place)}
					/>
				{/snippet}
			</Field>
			<Field label={COPY.newPlace} help={COPY.newHelp}>
				{#snippet control({ id, describedBy })}
					<div class="with-choice">
						<span class="chosen">
							{#if moving.newStart}<PathText path={moving.newStart} />{:else}{COPY.notChosen}{/if}
						</span>
						<Button
							{id}
							aria-label={`${COPY.choose} ${COPY.newPlace}`}
							aria-describedby={describedBy}
							icon="folder"
							onclick={() => void sheet?.show()}
						>
							{COPY.choose}
						</Button>
					</div>
				{/snippet}
			</Field>
			<MoreAbout text={COPY.more} />
			<div class="buttons">
				<Cancel type="button" class="cancel">{COPY.close}</Cancel>
				<Hint
					onlyWhy
					heading={COPY.find}
					sentence={running
						? GREYED.checkRunning
						: moving.oldStart.trim() && moving.newStart.trim()
							? ''
							: GREYED.noPlaces}
				>
					<Button
						type="submit"
						disabled={moving.busy || running || !moving.oldStart.trim() || !moving.newStart.trim()}
					>
						{COPY.find}
					</Button>
				</Hint>
			</div>
		</form>

		{#if moving.refusal}
			<Problem message={moving.refusal} />
		{/if}

		{#if moving.planned !== null}
			{#if moving.planned.length === 0}
				<p class="quiet">{COPY.none}</p>
			{:else}
				<div class="planned">
					<ul class="relocate-folders" aria-label="Library folders">
						{#each moving.planned as folder (folder.root_id)}
							{@const result = resultOf(folder.root_id)}
							<li class="relocate-folder">
								<Hint
									onlyWhy
									heading={folder.name}
									sentence={running
										? GREYED.checkRunning
										: result?.verdict === 'refused'
											? GREYED.folderRefused
											: ''}
								>
									<Checkbox
										label={folder.name}
										state={moving.chosen.includes(folder.root_id) ? 'on' : 'off'}
										disabled={running || result?.verdict === 'refused'}
										onchange={(next) => moving.toggle(folder.root_id, next === 'on')}
									/>
								</Hint>
								<div class="words">
									<span class="name">{folder.name}</span>
									<span class="path">{folder.path}</span>
									<span class="path">{folder.new_path}</span>
									{#if result && (result.state === 'listing' || result.state === 'opening')}
										<ProgressBar value={null} label={`${COPY.checking}: ${folder.name}`} />
										<span class="said">
											{result.state === 'opening'
												? COPY.opening
												: COPY.listed(result.folders_listed, result.files_found)}
										</span>
									{:else if result && result.state !== 'waiting'}
										<span
											class="said"
											class:bad={result.verdict === 'refused'}
											class:caution={result.verdict === 'some_missing'}
										>
											<HistorySentence
												pieces={result.said_pieces ?? []}
												what={result.said}
												detail={result.which ?? []}
											/>
										</span>
									{/if}
								</div>
							</li>
						{/each}
					</ul>

					{#if moving.someMissing}
						<label class="go-on">
							<Checkbox
								label={COPY.goOn}
								state={moving.goOn ? 'on' : 'off'}
								onchange={(next) => (moving.goOn = next === 'on')}
							/>
							<span class="quiet">{COPY.goOn}</span>
						</label>
					{/if}

					<div class="buttons">
						{#if running}
							<Button onclick={() => void moving.cancelCheck()}>{COPY.cancel}</Button>
						{:else}
							<Hint
								onlyWhy
								heading={COPY.check}
								sentence={moving.chosen.length > 0 ? '' : GREYED.nothingTicked}
							>
								<Button
									disabled={moving.busy || moving.chosen.length === 0}
									onclick={() => void moving.startCheck()}
								>
									{COPY.check}
								</Button>
							</Hint>
						{/if}
						<Hint onlyWhy heading={COPY.change} sentence={whyNotYet}>
							<Button
								tone="primary"
								icon="drive_file_move"
								disabled={moving.busy || !moving.ready}
								onclick={() => void change()}
							>
								{COPY.change}
							</Button>
						</Hint>
					</div>
				</div>
			{/if}
		{/if}
	{/snippet}
</Modal>

<!-- The copy is usually on another drive or share, so the drives are offered first. -->
<FolderSheet
	bind:this={sheet}
	bind:open={choosing}
	scope="machine"
	title={COPY.newPlace}
	help={COPY.pickNew}
	use={COPY.useNew}
	onchoose={({ path }) => {
		moving.newStart = path;
	}}
/>

<style>
	.places {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.with-choice {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	/* The place, as long as it is, cut rather than widening the sheet. */
	.chosen {
		flex: 1;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font: var(--text-body);
		color: var(--sift-ink-2);
	}

	.last {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
		margin-block-end: var(--space-3);
	}

	/* The folders, the tick and the presses, each clear of the next. */
	.planned {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		margin-block-start: var(--space-4);
	}

	.go-on {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		cursor: pointer;
	}

	.relocate-folders {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.relocate-folder {
		display: flex;
		align-items: start;
		gap: var(--space-3);
	}

	.words {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
		flex: 1;
	}

	.name {
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.path {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font: var(--text-micro);
		color: var(--sift-ink-3);
	}

	.said {
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.said.caution {
		color: var(--sift-warn);
	}

	.said.bad {
		color: var(--sift-bad-text);
	}
</style>
