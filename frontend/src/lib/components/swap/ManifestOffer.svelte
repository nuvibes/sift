<script lang="ts">
	/* NOT ON THE GALLERY: it reads the tunnels and weighs each answer on the server. The gallery draws its list, the Manifest with ticks (`a-swap-step-by-step`). */
	/*
	 * What the other device offered, as the Manifest, and the guest's answer to it: a tick per group
	 * and per file, the after number on each row ("203 -> 612"), the files already here held back
	 * with their two reasons apart, and what the ticks as they stand would bring, weighed by the
	 * server after each change (`weighAnswer`), since which files a skip drops is the server's rule.
	 *
	 * A person skipped goes as its index (`skipped`), any other group by its key (`skipped_groups`),
	 * and a single file by its key (`unticked`). A file that only looks like one here is listed
	 * unticked, and a tick sends its key (`ticked`).
	 */
	import { onMount } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import { Button, Panel, Hint } from '$lib/components/common';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import {
		deviceWords,
		filesAndBytes,
		HELD_SEEN,
		heldWords,
		joined,
		throughWords,
		uncomparedWords
	} from './manifest';
	import SharedUnderTwo from './SharedUnderTwo.svelte';
	import SwapManifest from './SwapManifest.svelte';
	import { roomWords, swapTunnels, weighAnswer, type SwapWeight } from './swap';
	import type { ManifestGroup, Session, Tunnel } from './wire';
	import { GREYED, momentary } from '$lib/tips/greyed';

	interface Props {
		session: Session;
		busy?: boolean;
		ontake: (
			skipped: number[],
			unticked: string[],
			skippedGroups: string[],
			ticked: string[]
		) => void;
	}

	let { session, busy = false, ontake }: Props = $props();

	const groups = $derived<ManifestGroup[]>(session.manifest ?? []);
	/* The offer's people by their place in it, for the files counted under two of them. */
	const people = $derived(
		new Map(
			// A person with no name here is left out: the sentence says "another person" for them.
			groups.flatMap((one) =>
				one.kind === 'person' && one.index !== null && one.name !== null
					? [[one.index, one.name] as const]
					: []
			)
		)
	);
	const choose = {
		skipped: new SvelteSet<string>(),
		unticked: new SvelteSet<string>(),
		ticked: new SvelteSet<string>()
	};

	/* The answer, split as the take route reads it. */
	function answer(): { skipped: number[]; unticked: string[]; groups: string[]; ticked: string[] } {
		const people: number[] = [];
		const others: string[] = [];
		for (const key of choose.skipped) {
			const group = groups.find((one) => one.key === key);
			if (group?.kind === 'person' && group.index !== null) people.push(group.index);
			else others.push(key);
		}
		return {
			skipped: people.sort((a, b) => a - b),
			unticked: [...choose.unticked].sort(),
			groups: others.sort(),
			ticked: [...choose.ticked].sort()
		};
	}

	/* What everything not already here comes to, until a tick changes; then the server's weighing. */
	const lacking = $derived({
		files: session.offer?.files ?? groups.reduce((sum, one) => sum + one.to_take, 0),
		bytes: session.offer?.bytes ?? 0
	});
	let weighed = $state<SwapWeight | null>(null);
	let asked = 0;
	/* Weighed always, the whole offer too: the answer's room is only the server's to read. */
	$effect(() => {
		const said = answer();
		const mine = ++asked;
		weighAnswer(session.id, said.skipped, said.unticked, said.groups, said.ticked).then(
			(weight) => {
				if (mine === asked) weighed = weight;
			},
			() => {
				if (mine === asked) weighed = null;
			}
		);
	});
	const bringing = $derived(weighed ?? lacking);
	const room = $derived(weighed?.room ?? null);
	const short = $derived(room !== null && !room.fits);

	/* The rate the guest's tunnel last measured, for how long the ticked files take. */
	let tunnels = $state<Tunnel[]>([]);
	onMount(() => {
		swapTunnels().then(
			(read) => (tunnels = read),
			() => undefined
		);
	});
	const rate = $derived(tunnels.find((one) => one.name === session.tunnel_name)?.rate_bps ?? null);

	const from = $derived(deviceWords(session.peer_name, session.peer_device));
	const offered = $derived(
		filesAndBytes(session.offer?.offered_files ?? 0, session.offer?.offered_bytes ?? 0)
	);
	const lede = $derived(
		joined(
			from ? `From ${from}` : null,
			`${offered} offered`,
			`${counted(lacking.files)} you don't have`,
			throughWords(lacking.bytes, rate, null)
		)
	);
	const held = $derived(
		heldWords(
			groups.reduce((sum, one) => sum + one.held_same, 0),
			groups.reduce((sum, one) => sum + one.held_look, 0)
		)
	);

	const uncompared = $derived(uncomparedWords(session.offer?.uncompared));

	function take(): void {
		const said = answer();
		ontake(said.skipped, said.unticked, said.groups, said.ticked);
	}

	/* Every group skipped, sent as the answer: nothing comes. */
	function skipAll(): void {
		for (const group of groups) if (!group.left_out) choose.skipped.add(group.key);
		take();
	}
</script>

<Panel label={from ? `What ${from} offered` : 'What the other person offered'}>
	<p class="lede">{lede}</p>
	<SwapManifest {groups} label="What the other person offered" sessionId={session.id} {choose} />
	{#if session.offer}
		<SharedUnderTwo screen={session.offer} sessionId={session.id} {people} />
	{/if}
	{#if held}<p class="note">{held} {HELD_SEEN}</p>{/if}
	{#if uncompared}<p class="note">{uncompared}</p>{/if}
	<p class="bringing">
		{bringing.files > 0
			? `You'll receive ${joined(filesAndBytes(bringing.files, bringing.bytes), throughWords(bringing.bytes, rate, null))}.`
			: "You won't receive anything."}
	</p>
	{#if room && bringing.files > 0}<p class="note" class:short>{roomWords(room)}</p>{/if}
	<div class="finish">
		<Button
			tone={phoneWidth.yes ? 'secondary' : 'quiet'}
			disabled={momentary(busy)}
			onclick={skipAll}
		>
			Skip all
		</Button>
		<Hint
			onlyWhy
			heading="Receive selected files"
			sentence={bringing.files === 0 ? GREYED.nothingTicked : short ? GREYED.noRoom : ''}
		>
			<Button tone="primary" {busy} disabled={bringing.files === 0 || short} onclick={take}>
				{bringing.files === 0
					? 'Receive selected files'
					: bringing.files === 1
						? 'Receive 1 file'
						: `Receive ${counted(bringing.files)} files`}
			</Button>
		</Hint>
	</div>
</Panel>

<style>
	.lede,
	.note,
	.bringing {
		margin: 0;
	}

	.lede,
	.bringing {
		font-variant-numeric: tabular-nums;
	}

	.note {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.note.short {
		color: var(--sift-bad-text);
	}

	.finish {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-2);
	}
</style>
