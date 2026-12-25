# bellhaven-sync

Python 3.9+, no dependencies.

1. Create `.env` containing `BELLHAVEN_TOKEN=your_token`
2. `python app.py`, open http://127.0.0.1:8000, approve or reject
3. Daily run: `crontab.txt` (`pipeline.py` only reads the CRM)

## How it works
- **Scraper:** crawls from the home page, not just the directory. The directory lists 34; the home page says 35 (Findlay).
- **Matching:** normalised street + city + state. Name is used only for PO Box billing addresses. Same name at a different address is not a match.
- **Nothing writes without approval.**
- **Re-runs:** each proposal has an ID hashed from the exact change. Decided IDs (`decisions.json`) are not proposed again. Retired accounts are ignored.

## Judgement calls
- **Billing SOP:** revenue > 0 and open AR > 0 means the old account is not re-parented. A new account is created and linked (Marietta, Tiffin).
- **Sandusky:** off the website, open AR, and Millstone already has an account at that address, so the old account links to it instead of creating another.
- **Alliance, Coldwater:** off the website with no proof of a new owner: Needs Review, parent unchanged.
- **Duplicates:** survivor is chosen by Bellhaven parent, then billing history, phone, name, ID.
- **Kettering:** three accounts, none under Bellhaven, no billing or phone signal. The survivor is effectively an ID tie-break (medium confidence).
- **Union Square:** the CRM account in New Albany is at 240 Market St, the website says 118 Union Square Dr, and phones differ. Treated as a separate facility.
- **Phones** are not overwritten: they are outside the requested scrape fields.

## Limits
- Tested against a mock built from an export of the CRM.
- Scheduled runs and the review app must share this folder.
