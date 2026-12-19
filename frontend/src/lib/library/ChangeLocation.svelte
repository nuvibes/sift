<script lang="ts">
	/* Change location: library folders pointed at a copy of their files elsewhere, after a check
	   of the new place. The folders under the old place change together or not at all. */

	import {
		Button,
		Checkbox,
		Field,
		Note,
		Problem,
		ProgressBar,
		TextInput
	} from '$lib/components/common';
	import Modal from '$lib/components/common/Modal.svelte';
	import { bridge } from '$lib/bridge';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { libraryChanges } from '$lib/library/changes.svelte';
	import { COPY } from '$lib/settings-ui/Library.search';
	import { ChangeLocation, type FolderCheck } from './change-location.svelte';

	interface Props {
		open?: boolean;
		/** Where the folders are now, as the dialog first offers it. */
		from?: string;
		/** The library folders picked, by id: only these are ticked. None named is all of them. */
		picked?: string[];
		/** Whether this device may open the folder dialog of the computer running Sift. */
		canChoose?: boolean;
		/** Told once the folders changed, to read the library again. */
		onchanged?: () => void;
	}

	let {
		open = $bindable(false),
		from = '',
		picked = [],
		canChoose = false,
		onchanged
	}: Props = $props();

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

	async function choose() {
		const chosen = await bridge.chooseFolder();
		if (chosen !== null) moving.newStart = chosen;
	}

	function resultOf(rootId: string): FolderCheck | undefined {
		return moving.check?.folders.find((one) => one.root_id === rootId);
	}

	/* The folders picked hold for the place they were picked in, not for another one typed. */
	function find() {
		void moving.plan(picked.length > 0 && moving.oldStart === from ? picked : undefined);
	}

	const running = $derived(moving.check?.state === 'running');

	async function change() {
		const changed = await moving.change();
		if (!changed) return;
		open = false;
		libraryChanges.changed();
		onchanged?.();
		toasts.show([COPY.changed(changed.moved.length), '. ', changed.notes.join(' ')].join(''), {
			tone: 'success'
		});
	}
</script>

<Modal bind:open title={COPY.name} description={COPY.lede} sheetClass="change-location">
	{#snippet children({ Cancel })}
		{#if moving.last && moving.planned === null}
			<div class="last">
				<Note>
					{COPY.last(moving.last.root_ids.length, moving.last.from_start, moving.last.to_start)}
				</Note>
				<Button size="small" icon="undo" disabled={moving.busy} onclick={() => void moving.undo()}>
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
					<TextInput {id} bind:value={moving.oldStart} {describedBy} autocomplete="off" />
				{/snippet}
			</Field>
			<div class="with-choice">
				<Field label={COPY.newPlace} help={COPY.newHelp}>
					{#snippet control({ id, describedBy })}
						<TextInput {id} bind:value={moving.newStart} {describedBy} autocomplete="off" />
					{/snippet}
				</Field>
				{#if canChoose}
					<Button size="small" icon="folder" onclick={() => void choose()}>{COPY.choose}</Button>
				{/if}
			</div>
			<div class="buttons">
				<Cancel type="button" class="cancel">{COPY.close}</Cancel>
				<Button
					type="submit"
					disabled={moving.busy || running || !moving.oldStart.trim() || !moving.newStart.trim()}
				>
					{COPY.find}
				</Button>
			</div>
		</form>

		{#if moving.refusal}
			<Problem message={moving.refusal} />
		{/if}

		{#if moving.planned !== null}
			{#if moving.planned.length === 0}
				<p class="quiet">{COPY.none}</p>
			{:else}
				<ul class="relocate-folders" aria-label="Library folders">
					{#each moving.planned as folder (folder.root_id)}
						{@const result = resultOf(folder.root_id)}
						<li class="relocate-folder">
							<Checkbox
								label={folder.name}
								state={moving.chosen.includes(folder.root_id) ? 'on' : 'off'}
								disabled={running || result?.verdict === 'refused'}
								onchange={(next) => moving.toggle(folder.root_id, next === 'on')}
							/>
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
										{result.said}
									</span>
								{/if}
							</div>
						</li>
					{/each}
				</ul>

				{#if moving.someMissing}
					<Checkbox
						label={COPY.goOn}
						state={moving.goOn ? 'on' : 'off'}
						onchange={(next) => (moving.goOn = next === 'on')}
					/>
					<span class="quiet">{COPY.goOn}</span>
				{/if}

				<div class="buttons">
					{#if running}
						<Button onclick={() => void moving.cancelCheck()}>{COPY.cancel}</Button>
					{:else}
						<Button
							disabled={moving.busy || moving.chosen.length === 0}
							onclick={() => void moving.startCheck()}
						>
							{COPY.check}
						</Button>
					{/if}
					<Button
						tone="primary"
						icon="drive_file_move"
						disabled={moving.busy || !moving.ready}
						onclick={() => void change()}
					>
						{COPY.change}
					</Button>
				</div>
			{/if}
		{/if}
	{/snippet}
</Modal>

<style>
	.places {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.with-choice {
		display: flex;
		align-items: end;
		gap: var(--space-2);
	}

	.with-choice > :global(:first-child) {
		flex: 1;
	}

	.last {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
		margin-block-end: var(--space-3);
	}

	.relocate-folders {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin-block-start: var(--space-4);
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
