<script lang="ts">
	import { onMount } from 'svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import { accelWatch } from '$lib/jobs/accelerator.svelte';
	import { size } from '$lib/library/facts';
	import { askAgainWhile } from './ask-again.svelte';
	import ActionRow from './ActionRow.svelte';
	import FactRow from './FactRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { COPY } from './GraphicsCard.search';
	import type { GraphicsCardState } from './graphics-card-state.svelte';
	import { momentary } from '$lib/tips/greyed';

	let { card }: { card: GraphicsCardState } = $props();

	onMount(() => {
		void card.read();
		void accelWatch.resume();
	});

	$effect(() => {
		if (accelWatch.outcome !== null) void card.read();
	});

	const accel = $derived(card.accel);

	askAgainWhile(
		() => accel?.device_checking === true,
		() => card.reread()
	);

	const download = $derived(size(accel?.download_bytes) ?? COPY.install.defaultSize);
	const room = $derived(
		(accel && accel.peak_bytes > 0 ? size(accel.peak_bytes) : null) === null
			? COPY.install.defaultRoom
			: COPY.install.room(size(accel?.peak_bytes) ?? '')
	);

	const help = $derived.by(() => {
		if (accel === null) return undefined;
		if (!accel.supported) {
			return COPY.unsupported;
		}
		if (accel.device_checking) {
			return COPY.checking;
		}
		if (accel.already_capable) {
			return COPY.alreadyCapable;
		}
		if (accel.installed) {
			return COPY.ready;
		}
		return COPY.missing;
	});
</script>

{#if accel}
	<SettingGroup id="performance.graphics_card" heading={COPY.name} {help} />

	{#if accelWatch.running}
		<ProgressBar value={accelWatch.fraction * 100} label={COPY.downloading} />
		<FactRow
			label={accelWatch.waiting ? COPY.waiting : COPY.downloadingNow}
			fact={accelWatch.status}
			help={COPY.leave}
		/>
	{:else if accel.installed}
		<ActionRow
			label={COPY.test.label}
			help={COPY.test.help}
			action={card.testing ? COPY.test.testing : COPY.test.action}
			icon="readiness_score"
			disabled={momentary(card.testing)}
			note={card.tested ? (card.tested.works ? COPY.test.passed : COPY.test.refused) : undefined}
			onclick={() => void card.test()}
		/>
		{#if card.tested && !card.tested.works}
			<FactRow label={COPY.test.said} fact={card.tested.problem ?? COPY.test.noModel} stacked />
		{/if}
	{:else if accel.supported && !accel.already_capable}
		<ActionRow
			label={COPY.install.label}
			help={COPY.install.help}
			action={COPY.install.action}
			icon="download"
			note={COPY.install.note(download, room)}
			disabled={accel.device_checking}
			why={accel.device_checking ? COPY.checking : ''}
			onclick={() => void card.install()}
		>
			{#snippet disclosure()}
				<p>{COPY.why}</p>
				<p>{COPY.install.more}</p>
			{/snippet}
		</ActionRow>
	{/if}

	{#if accelWatch.outcome && !accelWatch.running}
		<FactRow label={COPY.lastDownload} fact={accelWatch.outcome} stacked />
	{/if}
{/if}
