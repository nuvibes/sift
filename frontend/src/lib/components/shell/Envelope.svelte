<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Popover from '$lib/components/common/Popover.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { inbox as live, type InboxLike } from '$lib/messages/inbox.svelte';
	import MessagesPanel from '$lib/messages/MessagesPanel.svelte';
	import UnreadBadge from '$lib/messages/UnreadBadge.svelte';
	import { MESSAGES } from '$lib/messages/messages-words';
	import Icon from '$lib/components/Icon.svelte';

	interface Props {
		inbox?: InboxLike;
		open?: boolean;
		row?: boolean;
	}

	let { inbox = live, open = $bindable(false), row = false }: Props = $props();

	let now = $state(Date.now() / 1000);

	$effect(() => {
		if (inbox === live) live.follow();
	});

	function opened(isOpen: boolean) {
		if (isOpen) {
			now = Date.now() / 1000;
			void inbox.open();
		} else inbox.close();
	}
</script>

<Popover
	bind:open
	onOpenChange={opened}
	side="bottom"
	align="end"
	sideOffset={8}
	label={MESSAGES.title}
	width="min(26rem, calc(100vw - 2 * var(--space-4)))"
	fromTheBar
>
	{#snippet trigger({ props })}
		{#if row}
			<div class="place">
				<Pressable
					{...props}
					feedback="wash"
					radius="sm"
					aria-label={MESSAGES.envelope(inbox.unread)}
				>
					<span class="go">
						<Icon name="mail" size={20} />
						<span class="name">{MESSAGES.title}</span>
						<UnreadBadge unread={inbox.unread} />
						<span class="onward"><Icon name="chevron_right" size={20} /></span>
					</span>
				</Pressable>
			</div>
		{:else}
			<span class="envelope">
				<Tooltip label={MESSAGES.title} placement="bottom">
					<Button
						{...props}
						tone="ghost"
						icon="mail"
						aria-label={MESSAGES.envelope(inbox.unread)}
					/>
				</Tooltip>
				<span class="corner"><UnreadBadge unread={inbox.unread} /></span>
			</span>
		{/if}
	{/snippet}

	<MessagesPanel {inbox} {now} onleave={() => (open = false)} />
</Popover>

<style>
	.envelope {
		position: relative;
		display: inline-flex;
	}

	.corner {
		position: absolute;
		inset-block-start: 0;
		inset-inline-end: 0;
		pointer-events: none;
	}

	.place {
		display: grid;
	}

	.go {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		min-block-size: var(--touch-target);
		padding-inline: var(--space-3);
		color: var(--sift-ink);
		font: var(--text-body);
	}

	.name {
		flex: 1;
		min-inline-size: 0;
		text-align: start;
	}

	.onward {
		display: inline-flex;
		color: var(--sift-ink-3);
	}
</style>
