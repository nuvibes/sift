<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import CopiesChoice from '$lib/components/CopiesChoice.svelte';
	import { copiesOf, type FileCopy } from '$lib/organize/copies';
	import ClipPanel from '$lib/components/edit/ClipPanel.svelte';
	import PicturePanel from '$lib/components/edit/PicturePanel.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { spriteUrl } from '$lib/entity/art';
	import {
		frame as askFrame,
		preflight as askServer,
		start as startEditing,
		type EditableAsset,
		type EditRequest,
		type EditStep,
		type EditVerdict
	} from '$lib/edit/edit.svelte';
	import {
		FACING_FORWARD,
		boxMirroredAcross,
		boxMirroredDown,
		boxTurnedLeft,
		boxTurnedRight,
		framed,
		isWhole,
		mirroredAcross,
		mirroredDown,
		turnSteps,
		turnedLeft,
		turnedRight,
		wholeOf,
		type Box,
		type Facing,
		type Frame
	} from '$lib/edit/geometry';
	import { toasts } from '$lib/shell/toasts.svelte';

	interface Props {
		open?: boolean;
		asset: EditableAsset;
		mode?: 'trim' | 'gif';
		onqueued?: () => void;
	}

	let { open = $bindable(false), asset, mode = 'trim', onqueued }: Props = $props();

	const isStill = $derived(asset.media_type === 'image');
	const runningMs = $derived(asset.duration_ms ?? 0);

	let source = $state<Frame>({ width: 0, height: 0 });
	let facing = $state<Facing>(FACING_FORWARD);
	let box = $state<Box>({ left: 0, top: 0, width: 0, height: 0 });
	let startMs = $state(0);
	let endMs = $state(0);
	let kind = $state<'trim' | 'clip' | 'gif'>('trim');
	let typedName = $state<string | null>(null);

	let copies = $state<FileCopy[] | null>(null);
	let beside = $state<string | null>(null);

	let answer = $state<EditVerdict | null>(null);
	let asking = $state(false);
	let starting = $state(false);
	let failed = $state<string | null>(null);

	const frame = $derived(framed(source, facing));
	const cropped = $derived(!isWhole(box, frame));

	$effect(() => {
		if (!open) return;
		const id = asset.id;
		settle({ width: asset.width ?? 0, height: asset.height ?? 0 });
		copies = null;
		beside = null;
		void copiesOf(id)
			.then((found) => {
				if (id !== asset.id) return;
				copies = found;
				beside = found.length > 1 ? found[0].location_id : null;
			})
			.catch(() => {
				if (id === asset.id) copies = [];
			});
		void askFrame(id)
			.then((seen) => {
				if (id !== asset.id || !seen.width || !seen.height) return;
				if (seen.width === source.width && seen.height === source.height) return;
				settle({ width: seen.width, height: seen.height });
			})
			.catch(() => {});
	});

	function settle(seen: Frame): void {
		source = seen;
		facing = FACING_FORWARD;
		box = wholeOf(seen);
		startMs = 0;
		endMs = runningMs;
		kind = mode;
		typedName = null;
		answer = null;
	}

	function turn(which: 'left' | 'right' | 'across' | 'down'): void {
		const was = frame;
		if (which === 'right') {
			box = boxTurnedRight(box, was);
			facing = turnedRight(facing);
		} else if (which === 'left') {
			box = boxTurnedLeft(box, was);
			facing = turnedLeft(facing);
		} else if (which === 'across') {
			box = boxMirroredAcross(box, was);
			facing = mirroredAcross(facing);
		} else {
			box = boxMirroredDown(box, was);
			facing = mirroredDown(facing);
		}
	}

	const steps = $derived<EditStep[]>(
		isStill
			? [
					...turnSteps(facing).map((one) => ({ operation: 'rotate' as const, turn: one })),
					...(cropped
						? [
								{
									operation: 'crop' as const,
									left: box.left,
									top: box.top,
									width: Math.max(1, box.width),
									height: Math.max(1, box.height)
								}
							]
						: [])
				]
			: [{ operation: kind, start_ms: startMs, duration_ms: Math.max(1, endMs - startMs) }]
	);

	const ASK_AFTER = 150;

	const nothingYet = $derived(steps.length === 0);

	const request = $derived<EditRequest>({
		steps,
		filename: typedName?.trim() ? typedName.trim() : null,
		location_id: beside,
		as_loop: false
	});

	$effect(() => {
		if (!open || nothingYet || copies === null) return;
		const asked = { ...request, steps: [...request.steps] };
		asking = true;
		failed = null;
		const timer = setTimeout(() => {
			void askServer(asset.id, asked)
				.then((result) => {
					answer = result;
				})
				.catch((error: unknown) => {
					answer = null;
					failed = faultOr(
						error,
						"Sift couldn't preview the result. Change a setting to try again."
					);
				})
				.finally(() => {
					asking = false;
				});
		}, ASK_AFTER);
		return () => clearTimeout(timer);
	});

	const ready = $derived(!asking && !starting && !nothingYet && (answer?.allowed ?? false));

	const original = $derived(asset.filename ?? '');
	const originalExtension = $derived(
		original.includes('.') ? original.slice(original.lastIndexOf('.')) : ''
	);
	const originalStem = $derived(
		originalExtension ? original.slice(0, -originalExtension.length) : original
	);

	const derivedName = $derived(answer?.output_filename ?? '');
	const extension = $derived(
		derivedName.includes('.') ? derivedName.slice(derivedName.lastIndexOf('.')) : originalExtension
	);
	const suggested = $derived(
		derivedName ? (extension ? derivedName.slice(0, -extension.length) : derivedName) : originalStem
	);
	const stem = $derived(typedName ?? suggested);

	async function confirm(): Promise<void> {
		starting = true;
		try {
			const result = await startEditing(asset.id, request);
			toasts.show(`Saving ${result.output_filename} in the background`);
			onqueued?.();
			open = false;
		} catch (error) {
			toasts.show("Sift couldn't save the copy", { tone: 'error', failure: error });
		} finally {
			starting = false;
		}
	}
</script>

{#snippet nameField()}
	<Field label="Filename of the copy">
		{#snippet control({ id, describedBy })}
			<div class="naming">
				<TextInput
					{id}
					{describedBy}
					type="text"
					value={stem}
					oninput={(event) => (typedName = event.currentTarget.value)}
				/>
				<span class="extension">{extension}</span>
			</div>
		{/snippet}
	</Field>
{/snippet}

<ConfirmDialog
	bind:open
	title={isStill ? 'Modify this picture' : 'Trim this video'}
	consequence={(copies?.length ?? 0) > 1
		? "Sift saves the result as a new file in the same folder. The original doesn't change."
		: "Sift saves the result as a new file in the same folder. The original doesn't change."}
	confirmLabel={starting ? 'Saving\u2026' : 'Save a copy'}
	confirmDisabled={!ready}
	destructive={false}
	onconfirm={() => void confirm()}
>
	{#snippet extra()}
		<div class="panel">
			{#if isStill}
				<PicturePanel
					src={`/api/assets/${asset.id}/stream`}
					{frame}
					{facing}
					bind:box
					onturn={turn}
					under={nameField}
				/>
			{:else}
				<ClipPanel
					src={`/api/assets/${asset.id}/stream`}
					durationMs={runningMs}
					bind:startMs
					bind:endMs
					bind:kind
					under={nameField}
				/>
			{/if}

			<CopiesChoice
				copies={copies ?? []}
				bind:value={beside}
				label={isStill ? 'Which copy to modify' : 'Which copy to trim'}
			/>

			<div class="says">
				{#if nothingYet}

				{:else if asking && !answer}
					<Empty scope="block" busy>Preparing the preview</Empty>
				{:else if failed}
					<Problem message={failed} />
				{:else if answer}
					{#if !answer.allowed && answer.reason}
						<Panel tone="caution" gap="sm">
							<p class="advisory" role="alert">
								<Icon name="warning" />
								{answer.reason}
							</p>
						</Panel>
					{/if}
					{#if answer.allowed && answer.result_width && answer.result_height}
						<p class="quiet">
							The copy will be {answer.result_width} by {answer.result_height} pixels.
						</p>
					{/if}
					{#if answer.converted_from}
						<p class="quiet">
							Sift can't save {answer.converted_from.toUpperCase()} files, so it saves the copy as a JPEG.
						</p>
					{/if}
					{#if answer.approximate_start}
						<p class="quiet">
							This only takes a few seconds and doesn't reduce the quality. The copy may start
							slightly before the point you chose.
						</p>
					{:else if answer.allowed && !isStill && kind !== 'gif'}
						<p class="quiet">This only takes a few seconds and doesn't reduce the quality.</p>
					{:else if answer.allowed && answer.lossy}
						<p class="quiet">
							Saving in this format compresses the picture again, which slightly reduces its
							quality.
						</p>
					{/if}
				{/if}
			</div>
		</div>
	{/snippet}
</ConfirmDialog>

<style>
	.panel {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin-block-end: var(--space-5);
	}

	.naming {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.naming :global(.text-input) {
		flex: 1 1 auto;
		min-inline-size: 0;
	}

	.extension {
		color: var(--sift-ink-2);
		font: var(--text-data);
	}

	.says {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-block-size: 4.5rem;
	}

	.advisory {
		display: flex;
		gap: var(--space-2);
		align-items: flex-start;
		margin: 0;
		font: var(--text-body-sm);
	}
</style>
