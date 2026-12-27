# Counter check

A small phone app for shopkeepers. It answers one question each morning: **is the QR code on my counter still mine?**

**Open it on a phone:** <https://sashank321.github.io/counter-check/>

It works with real UPI and Bharat QR codes and without internet after the first visit. It has no login, no server and no AI. It never touches money. Saved codes stay on the phone, and the page is blocked from sending data anywhere.

## How a shopkeeper uses it

1. **Save once.** Scan the code from the shop's own payment app, shown on another phone. The app warns against scanning the counter sticker, because it may already be changed. Confirm the UPI ID, then receive ₹1 to be sure. Save every code the shop displays.
2. **Check every morning.** Point the phone at each code. A green tick means it is yours. A red cross means remove it, with steps and a button to call 1930.
3. **Set a reminder.** One button opens the phone's calendar with a daily 8 am entry. It contains no shop details.
4. **Practise.** Six short spoken stories, three scams and three genuine, with the answer straight away.

Every message is shown in English, Hindi or Telugu, and spoken if the phone has that voice.

## What was tested

Tests use generated images and simulated camera video in Chrome on a computer, with the bundled reader. Many Android phones use a built-in reader instead, which was not tested.

| Condition | Result |
| --- | --- |
| Turned, upside down, seen from the side, far away, slightly blurred | Read |
| Dark room with grain, half in shadow, faded print, strong shine | Read |
| Corner torn off, logo in the middle | Read |
| Badly blurred, or a corner square missing | Not read. The app asks for another try |
| Any damaged code read as a different account | Never happened |
| Fake beside a genuine code, 12 layouts | Fake found every time |

It also refuses codes that open websites, ask for collect or mandate approval, repeat a field, or use look-alike letters. It asks again the next day, works offline, and explains blocked cameras and storage. An old gallery photo is refused.

## Limits

- **If a scammer's code is saved during setup, the app will trust it.** Someone should help with the first setup.
- A genuine code that was not saved is reported as "not your code".
- The reminder is a calendar entry they must choose to add. It needs a calendar app and internet once.
- It checks only the moment of the scan. A code can be swapped later that day.
- Clearing browser data removes the saved codes. Anyone holding the unlocked phone can change them.
- It cannot find who owns an account or report it automatically.
- Hindi and Telugu wording needs a check by native speakers. No shopkeeper has used it yet.

## Try it on this computer

```powershell
npm ci
npm run build:counter
python -m http.server 8090 --bind 127.0.0.1 --directory counter/dist
```

Open `http://127.0.0.1:8090`. Phones allow the camera only over HTTPS, so use the public link for a trial.

## Publish an update

The public page is a built copy in [sashank321/counter-check](https://github.com/sashank321/counter-check), served by GitHub Pages. Run `npm run build:counter`, copy the contents of `counter/dist` over that repository's files, then commit and push. Phones pick up the new version the next time the app is opened with internet, and use it from the opening after that. Saved codes are kept.

Run `npm run test:counter` for the rules. `node tests/browser_counter.cjs` needs Playwright and Chrome. Set `QR_CAMERA=1` with ffmpeg installed to include simulated video.

## A first trial

Ask two or three shopkeepers for permission. Take no money, and do not collect their UPI IDs or photograph their codes.

1. Say only: "This checks whether your QR code is still yours." Do not explain the buttons.
2. Help with the first save from their own payment app, including the ₹1 test.
3. Show a printed practice code that is not theirs. **Watch whether they know what the red cross means.** Take the practice code away afterwards.
4. Return after a week. The seven boxes on the first screen show which days they checked.

Write down where they hesitated, words they did not understand, how long a scan took, and whether they already own a soundbox. Stop recommending the app if people do not check without being reminded.
