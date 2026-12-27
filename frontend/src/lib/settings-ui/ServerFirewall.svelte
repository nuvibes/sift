<script lang="ts">
	/* Windows Firewall on the computer running Sift, seen from another computer. */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import { Button, Note } from '$lib/components/common';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import {
		openServerFirewall,
		readServerFirewall,
		type ServerFirewall
	} from '$lib/desktop/server-shell';
	import FactRow from './FactRow.svelte';
	import { COPY } from './General.search';
	import { momentary } from '$lib/tips/greyed';

	let { machine, port }: { machine: string | null; port: number } = $props();

	const WORDS = COPY.server.firewall;

	let firewall = $state<ServerFirewall | null>(null);
	let opening = $state(false);
	let problem = $state<string | null>(null);

	onMount(() => {
		void readServerFirewall().then((answer) => (firewall = answer));
	});

	async function open() {
		opening = true;
		problem = null;
		try {
			firewall = await openServerFirewall('private');
			if (firewall.state !== 'open') problem = WORDS.unchanged;
		} catch (error) {
			problem = faultOr(error, WORDS.unchanged);
		} finally {
			opening = false;
		}
	}

	const fact = $derived(
		firewall === null || firewall.state === 'unknown'
			? WORDS.unknown
			: firewall.state === 'open'
				? WORDS.open(port)
				: WORDS.closed
	);
</script>

<FactRow label={WORDS.label} {fact} />
{#if firewall?.state === 'closed'}
	<LabelledRow help={WORDS.approveThere} wide>
		<Button onclick={() => void open()} disabled={momentary(opening)}>
			{opening ? WORDS.waiting(machine) : WORDS.action}
		</Button>
	</LabelledRow>
	{#if problem !== null}
		<Note>{problem}</Note>
	{/if}
{/if}
