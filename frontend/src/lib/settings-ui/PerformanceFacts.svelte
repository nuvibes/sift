<script lang="ts">
	/* LIVE: nothing moves it (what the computer is made of, read once as Sift starts, and how it has
	   kept up since, read as the pane opens) */
	/* Performance on a phone, where it is read only: whether Sift keeps up, and what it runs on. */
	import { onMount } from 'svelte';
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import { fetchHealth, type ServerHealth } from '$lib/shell/health';
	import KeepingUp from './KeepingUp.svelte';
	import { COPY } from './Performance.search';
	import Readings from './Readings.svelte';

	type Hardware = components['schemas']['HardwareView'];

	let health = $state<ServerHealth | null>(null);
	let hardware = $state<Hardware | null>(null);

	onMount(async () => {
		health = await fetchHealth();
		try {
			hardware = await api.get<Hardware>('/performance/hardware');
		} catch {
			// As on the whole pane: a computer that will not describe itself is not drawn.
			hardware = null;
		}
	});

	const GIGABYTE = 1024 ** 3;

	const rows = $derived.by(() => {
		if (!hardware) return [];
		const memory = hardware.installed_ram_bytes ?? hardware.total_ram_bytes;
		const card = hardware.gpu_cards?.[0];
		const unnamed = hardware.cuda || hardware.rocm;
		return [
			{ name: COPY.hardware.cpu, value: hardware.cpu_model ?? COPY.hardware.unknown },
			{
				name: COPY.hardware.memory,
				value: memory ? `${Math.round(memory / GIGABYTE)} GB` : COPY.hardware.unknown
			},
			{
				name: COPY.hardware.gpu,
				value: card
					? (card.name ?? COPY.hardware.unnamedGpu)
					: unnamed
						? COPY.hardware.unnamedPresent
						: COPY.hardware.noGpu
			}
		];
	});
</script>

{#if health}<KeepingUp {health} selfTest={null} />{/if}
{#if rows.length > 0}
	<SectionHeading>{COPY.hardware.sifts}</SectionHeading>
	<Readings {rows} />
{/if}
