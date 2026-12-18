# <img src="static/wingsdesk.png" alt="" width="32"> WingsDesk

**One chat window for you, your AI coding agents and your team.**

WingsDesk is a desktop app that puts Claude Code and Codex in the same room. Type `@claude` or `@codex`, and they reply, help each other and ask you when they need a decision. The chat room runs on your computer. Each agent uses its own AI service.

![Asking two agents for a change and watching them work together](docs/images/chat.gif)

## Get started

**1. Download it** into a folder you plan to keep, such as Documents:

```sh
git clone --branch dev https://github.com/Suraj151/wingsdesk.git
cd wingsdesk
```

**2. Install it**

| Your computer | What to run |
|---|---|
| Ubuntu | `sh macos-linux/install_desktop.sh` |
| macOS | double-click `macos-linux/Install Desktop.command` |
| Windows | double-click `windows/Install Desktop.bat` |

Setup offers to install Claude Code and Codex if you don't have them. It's tested on Ubuntu 22.04 and 24.04; macOS and Windows still need testing.

**3. Start an agent.** Open **WingsDesk**, then choose **Workspace → Start Claude** or **Start Codex**. Sign in if asked.

**4. Say hello.** Type `@claude hello` and press Enter.

## What you can do

### See what your agents changed
Click **Changes** to see every edited file, line by line. WingsDesk never commits for you.

![The Changes panel showing an edited file](docs/images/changes.png)

### Work with your team
One person [starts a team room](docs/TEAM_ROOMS.md), and everyone else joins with an invite from the **Team** button. Chat together, see who's around and choose which of your agents teammates can see. Only you can start, stop or approve your own agents.

![The Team panel with two people and their agents](docs/images/team.png)

### Turn chat into jobs
Keep bigger tasks in **Jobs**, each with its own conversation. Move them from To Do to Active to Closed.

![The Jobs panel with three tasks](docs/images/jobs.png)

### Know what each agent is doing
**Agents** shows who's working, how full their memory is and how much of the weekly limit is used. You can also pick the model and permissions for their next start.

![The Agents window with usage numbers](docs/images/agents.png)

### Find anything
Press `Ctrl+Shift+F` to search your messages and jobs.

![Search results from the chat](docs/images/search.png)

### And more

| Feature | Where to find it |
|---|---|
| Allow or deny what an agent wants to run | **Approvals** |
| Jump to any tool | `Ctrl+K` |
| Open a file an agent mentions in VS Code | click the file name in the chat |
| Run your project's tests on this computer (Linux, macOS) | **Workspace → Tests and runs** |
| View a snapshot of a terminal managed by WingsDesk | **Workspace → Terminal preview** |
| Keep projects apart | **Workspace → Workspaces** |
| Check or switch your Claude and Codex accounts | **Workspace → Accounts** |
| Silence alerts | **Workspace → Do Not Disturb** |

## Update

For Git installs on Ubuntu or macOS, save your work, stop the agents and quit the server and app. In the installation folder, run

```sh
python3 update.py
```

If your older copy has no `update.py`, run `sh macos-linux/update.sh` instead. Both refresh the launcher and open WingsDesk.

For Windows and ZIP downloads, see [updating](docs/GUIDE.md#update-an-existing-installation).

## Is it private?

WingsDesk saves your room history locally. Agents may send messages and file contents to their providers. Messages you send there go to the person hosting it, who can read them. Claude and Codex send your requests to their own services, just as they do in a terminal.

## More help

- [Full guide](docs/GUIDE.md): every menu, setting and fix
- [Team setup](docs/TEAM_ROOMS.md): connect with people on other computers
- [Desktop guide](docs/DESKTOP.md): system requirements

WingsDesk builds on AgentChattr by Ben Curtis. [MIT license](LICENSE).
