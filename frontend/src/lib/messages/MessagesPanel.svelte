<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import type { Stepping } from '$lib/components/common/show-more.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import type { InboxLike } from './inbox.svelte';
	import MessageRow from '$lib/messages/MessageRow.svelte';
	import { MESSAGES } from './messages-words';

	interface Props {
		inbox: InboxLike;
		now: number;
		onleave?: () => void;
	}

	let { inbox, now, onleave }: Props = $props();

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
