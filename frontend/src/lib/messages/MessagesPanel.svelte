<script lang="ts">
	/*
	 * On the DESIGN GALLERY in every state, beside the envelope.
	 *
	 * The envelope's panel: its heading and Mark all as read, then the messages newest first, a
	 * first few and "Show N more" in steps. Reading, failed and empty each say so in the list's place.
	 */
	import {
		Button,
		Empty,
		Problem,
		SectionHeading,
		ShowMore,
		type Stepping
	} from '$lib/components/common';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import type { InboxLike } from './inbox.svelte';
	import MessageRow from '$lib/messages/MessageRow.svelte';
	import { MESSAGES } from './messages-words';

	interface Props {
		inbox: InboxLike;
		/** Unix seconds the times are said against. */
		now: number;
		/** After a row has taken you to its thing. */
		onleave?: () => void;
	}

	let { inbox, now, onleave }: Props = $props();

	/* The inbox reads each next few from the server itself; the presses only ask it to. */
	const steps: Stepping = {
		get shown() {
			return inbox.messages.length;
		},
		get total() {
			return inbox.total;
		},
		more: () => inbox.more(),
		fewer: () => inbox.fewer()
	};
</script>

<div class="panel">
	{#snippet readAll()}
		{#if inbox.unread > 0}
			<Button tone="ghost" icon="done_all" onclick={() => void inbox.readAll()}>
				{MESSAGES.readAll}
			</Button>
		{/if}
	{/snippet}
	<!-- A phone's sheet heads itself with the same word, so only the act stands there. -->
	{#if phoneWidth.yes}
		{#if inbox.unread > 0}<div class="head">{@render readAll()}</div>{/if}
	{:else}
		<SectionHeading band actions={readAll}>{MESSAGES.title}</SectionHeading>
	{/if}

	{#if inbox.state === 'failed'}
		<Problem failure={inbox.failure} message={MESSAGES.failed}>
			{#snippet action()}
				<Button tone="secondary" onclick={() => void inbox.open()}>
					{MESSAGES.again}
				</Button>
			{/snippet}
		</Problem>
	{:else if inbox.state !== 'read' && inbox.messages.length === 0}
		<Empty scope="block" icon="mail" busy>{MESSAGES.title}</Empty>
	{:else if inbox.messages.length === 0}
		<Empty scope="block" icon="mail">{MESSAGES.none}</Empty>
	{:else}
		<ul class="list" aria-label={MESSAGES.title}>
			{#each inbox.messages as message (message.id)}
				<MessageRow
					{message}
					{now}
					onpress={(one) => {
						void inbox.press(one);
						onleave?.();
					}}
					onshow={(one) => void inbox.press(one)}
					onremove={(one) => void inbox.remove(one)}
					onanswer={(one, action) => void inbox.answer(one, action)}
				/>
			{/each}
		</ul>
		<ShowMore of={steps} noun={MESSAGES.noun} />
	{/if}
</div>

<style>
	.panel {
		display: grid;
		gap: var(--space-2);
	}

	.head {
		display: flex;
		justify-content: flex-end;
	}

	.list {
		display: grid;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
	}
</style>
