<p align="center">
    <img src="https://raw.githubusercontent.com/burnlang/burn/master/assets/logo.svg" alt="Burn logo" width="128">
</p>

# discord.bn

A Discord library for [Burn](https://github.com/burnlang/burn), in the spirit of discord.js and discordgo: a gateway
client with typed events, slash commands, buttons, select menus and modals routed to handlers, and a REST client that
handles rate limits for you.

```burn
import "github.com/S42yt/discord.bn"
import "std/process"
import "std/random"

fun main() {
    var bot = new Client(env("DISCORD_TOKEN"), Intents.DEFAULT | Intents.MESSAGE_CONTENT)

    bot.textCommand("ping", fun(m: Message, args: [string]) {
        m.reply("Pong!")
    })

    bot.command(Command.slash("roll", "Rolls a die").addInteger("sides", "How many sides", false), fun(i: Interaction) {
        var sides = i.getInteger("sides") ?? 6
        i.reply("You rolled ${randomInt(1, sides)}")
    })

    bot.login()
}
```

A complete bot with embeds, a poll with buttons, a select menu, a modal, autocomplete, a context menu command and a
welcome message is in [examples/bot](examples/bot/src/main.bn).

## Install

```sh
ash install github.com/S42yt/discord.bn
```

Bots run as native executables (`burn run` or `burn build` with `target = "native"`, the default). The library uses
the system's OpenSSL for TLS, loaded when the bot connects:

| System | OpenSSL |
| --- | --- |
| Linux | `libssl3` (Debian, Ubuntu: `apt install libssl3`; most systems have it) |
| macOS | `brew install openssl@3` (or MacPorts) |
| Windows | the DLLs that come with [Git for Windows](https://git-scm.com/download/win), or any `libssl-3-x64.dll` on `PATH` |

`BURN_LIBSSL` and `BURN_LIBCRYPTO` name the two libraries when they are somewhere else. Certificates come from the
system; `SSL_CERT_FILE` names another bundle.

## Setting up a bot

1. Create an application in the [Developer Portal](https://discord.com/developers/applications), open **Bot** and
   press **Reset Token**. Keep the token secret: anyone with it controls the bot.
2. If the bot reads the text of messages (text commands such as `!ping`), turn on **Message Content Intent** on the
   same page. **Server Members Intent** is needed for `onMemberAdd`/`onMemberRemove`, **Presence Intent** for
   presences.
3. Invite it with **OAuth2 → URL Generator**: the scopes `bot` and `applications.commands`, and the permissions it
   needs.
4. Run it: `DISCORD_TOKEN=... burn run src/main.bn`.

Slash commands registered everywhere can take up to an hour to show up. While developing, set `bot.commandGuild` to the
id of a test server (right-click it with Developer Mode on, **Copy Server ID**), where changes show at once.

## The parts

**`Client`** connects to the gateway, sends heartbeats, reconnects and resumes the session when the connection drops,
and calls your handlers:

| Handler | Called for |
| --- | --- |
| `onReady(fun(Ready))` | the bot is connected |
| `onMessage`, `onMessageUpdate`, `onMessageDelete` | messages |
| `textCommand(name, fun(Message, [string]))` | messages like `!name arg arg` (`bot.prefix`, default `!`) |
| `command(Command, fun(Interaction))` | a slash or context menu command; the commands are registered when the bot is ready |
| `onAutocomplete(command, ...)` | typing into an option with autocomplete |
| `onComponent(customId, ...)` | buttons and select menus; `"poll:*"` matches every custom id starting with `poll:` |
| `onModal(customId, ...)` | submitted modals |
| `onReactionAdd`, `onReactionRemove` | reactions |
| `onGuildCreate`, `onGuildDelete`, `onMemberAdd`, `onMemberRemove` | servers and members |
| `on(event, fun(any))` | any gateway event by name, with Discord's JSON |
| `onError(fun(Exception))` | exceptions thrown by handlers |

Handlers run one after another. An exception in one is reported and does not stop the bot; an interaction that was
not answered gets a short "Something went wrong" reply, so the user does not wait. `bot.guilds` and `bot.channels` hold
the servers and channels the bot is in. `bot.setPresence("online", ActivityType.WATCHING, "the logs")` sets its status.

**Objects** (`Message`, `User`, `Member`, `Guild`, `Channel`, `Role`, `Interaction`, ...) are read from Discord's
JSON; `raw` holds the JSON for fields they do not have. Messages and interactions can answer themselves:
`m.reply`, `m.react`, `m.edit`, `m.delete`, `i.reply`, `i.replyEphemeral`, `i.defer` then `i.editReply`, `i.update`,
`i.showModal`, `i.followUp`.

**Builders** make what you send: `Embed`, `Button`, `SelectMenu`, `ActionRow`, `Modal` with `TextInput`,
`MessageOptions`, and `Command` with `CommandOption`. Setters return the builder, so they chain.

**`Rest`** (`bot.rest`, or `new Rest(token)` without a gateway) calls the API: messages, reactions, direct messages,
threads, roles, nicknames, timeouts, kicks, bans and commands, or any route with `request(method, path, body)`. It
waits when a route's rate limit is used up, and when Discord answers 429 it waits as long as Discord says and tries
again. Failed requests throw `DiscordError` with the HTTP status, Discord's error code and a hint for the common ones.

**Helpers** for message text: `bold`, `italic`, `codeBlock`, `inlineCode`, `spoiler`, `hyperlink`, `userMention`,
`channelMention`, `roleMention`, `timestampTag`, `escapeMarkdown` and `snowflakeTime`.

Lower down, `github.com/S42yt/discord.bn/net/tls`, `.../net/websocket` and `.../net/https` are a TLS client, a
WebSocket client and an HTTPS client of their own, usable for other services too.

## Errors you may see

- **"the token is not valid (close code 4004)"**: copy the token again from the Bot page.
- **"close code 4014 ... privileged intents"**: you asked for `MESSAGE_CONTENT`, `GUILD_MEMBERS` or
  `GUILD_PRESENCES` without turning it on in the Developer Portal.
- **Messages arrive with an empty `content`**: the bot lacks the Message Content intent.
- **"cannot load OpenSSL"**: install it (see above) or set `BURN_LIBSSL` and `BURN_LIBCRYPTO`.
- **Discord error 50013**: the bot is missing a permission in that channel or server.

## Development

```sh
burn test         # unit tests: builders, parsing, WebSocket frames
sh tests/e2e.sh   # a bot against a fake Discord on localhost (needs python3 and openssl)
```

The end-to-end test plays the gateway and the API over TLS: identify, a fragmented server with 1,501 channels, a text
command, a 429 that is retried, an error answer, a slash command, a button, a reconnect that resumes the session, a
missed heartbeat, and a wrong token.

## License

GPL-3.0, like Burn.
