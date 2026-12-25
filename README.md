# Eghodo

Eghodo helps estate developers in two ways:

- **Walkthroughs**: send the drawing of a house and get a furnished 3D house that buyers can walk
  through on a phone, with a film, a floor plan and a form for people who want to know more.
- **Site checks**: send a laser scan of the finished house. Eghodo compares it with the drawing and
  lists what is out of place, in millimetres, with a colour picture, a PDF and a link for each
  contractor.

## Set it up on Windows

You need Windows 10 or 11, 16 GB of memory and about 10 GB of free space.

1. Get the code. If you do not have Git, download the ZIP from GitHub and unzip it. Put it next to
   the Iwenna folder if you can, because Eghodo looks there first for the AI model.

   ```powershell
   git clone https://github.com/Ososese-A/eghodo.git
   cd eghodo
   ```

2. Run the setup. It installs Python, Node.js and the AI engine if they are missing.

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup.ps1
   ```

3. Open `.env` and fill in `MONGO_USERNAME` and `MONGO_PASSWORD`. They belong to a database user,
   which you make in MongoDB Atlas under **Database Access**. Also add your internet address under
   **Network Access**, or Atlas refuses the connection.
4. Start Eghodo. It opens at http://localhost:5070.

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start.ps1
   ```

To get a newer version later, close Eghodo, run `update.ps1` the same way, and start it again.

`.env` stays on your computer and Git ignores it. This repository is public, so never put a password
or key in any other file. After a change in `.env`, start Eghodo again.

## Try it without a drawing

This makes a two storey test house: a DXF drawing for each floor, an IFC model and a site scan with
seven mistakes hidden in it.

```powershell
cd eghodo_back
venv\Scripts\python samples\make_house.py
```

Make an estate and a house, send both DXF files from `eghodo_back\samples\house` and press the
build button. Then open **Site scans** and send `site_scan.laz`. The mistakes are listed in
`defects.json`, so you can see whether each one was found.

## What files it takes

| File | What to know |
| --- | --- |
| IFC | The best choice. One file for the whole house, with its heights. In Revit use **File, Export, IFC**. |
| DXF | The floor plan of each floor, lowest first. Sections, elevations, site plans and roof plans cannot be used. From AutoCAD use **Save As, DXF**. DWG cannot be read. |
| LAZ, LAS, PLY | The site scan, up to 4 GB, in metres. |

A DXF is flat, so it does not say how high the ceilings and windows are. Correct those heights on the
plan before you send a scan, or right work is listed as wrong.

## AI

Choose **Offline**, **Online** or **Off** in Settings. The AI only writes and sorts words. Every
measurement comes from the scan, and an answer with a number that was not measured is thrown away.

- **Offline** uses the model that [Iwenna](https://github.com/Ososese-A/Iwenna) downloaded. Eghodo
  looks next to its own folder, then in the usual places such as Documents and Desktop. If Iwenna is
  somewhere else, put that folder after `MODELS_DIR=` in `.env`, with `/` instead of `\`.
- **Online** uses Claude Opus 5.6. Put a key from https://platform.claude.com after
  `ANTHROPIC_API_KEY=`. House and room names, sizes and snag notes are then sent to Anthropic, which keeps
  them for 30 days.

To see what the offline AI would use, run `venv\Scripts\flask --app main check-ai` in `eghodo_back`.

## Films

The film in **Walkthrough** is made from the 3D house in your browser. It needs no AI, so the rooms
in it are always the rooms in the drawing.

For short mood films, Eghodo uses [ComfyUI](https://www.comfy.org) on your own computer instead of a
paid service such as Higgsfield. It works with any model that turns a picture into a film:

| Model | Graphics card | Good to know |
| --- | --- | --- |
| Wan 2.2 TI2V-5B | about 8 GB | Start with this one. Apache 2.0, free to sell with. It has no refusals built in, so it needs no abliterated version. |
| LTX-2.3 with an abliterated Gemma 3 12B text encoder | 24 GB or more | Better picture and sound. Free for companies that earn less than $10 million a year. |

1. In ComfyUI, open the image-to-video template for the model and run it once.
2. Give three boxes these titles: `eghodo_image` (the picture), `eghodo_prompt` (the words) and
   `eghodo_output` (the box that saves the film as mp4 or webm).
3. Choose **Export (API)** and put the path of that file after `COMFY_WORKFLOW=` in `.env`.

An AI film can change small things in a room, so Eghodo says so next to it. Do not sell from it alone.

## Payments

Payments go through [Bachs](https://bachs.io). Put your secret key after `BACHS_SECRET_KEY=`. A key
that starts with `sk_sandbox_` only takes test payments, so begin with that.

The prices are `PRICE_WALKTHROUGH` and `PRICE_SCAN` in `.env`, in naira. A price of 0 makes that part
free, and the first scan of every account is free.

Eghodo asks Bachs every minute whether an open payment is paid. When Eghodo has a public address, add
`https://YOUR-ADDRESS/api/bachs/messages` as a webhook in Bachs and put its secret after
`BACHS_WEBHOOK_SECRET=`, and it knows at once.

## Letting buyers open it

At `localhost` only you can open a walkthrough. For buyers it needs a server with a public https
address. Set `PUBLIC_URL` to that address and send its traffic to port 5070. On Linux, first install
`libegl1 libgl1 libgomp1 libx11-6`. Keep the `eghodo_data` folder between updates, because it holds
the drawings, houses and scans.

## Everyday commands

Run these in the `eghodo_back` folder.

| What | Command |
| --- | --- |
| Back up the database | `venv\Scripts\flask --app main backup` |
| Bring back a backup | `venv\Scripts\flask --app main restore ..\eghodo_data\backups\FILE` |
| New password | `venv\Scripts\flask --app main reset-password you@example.com` |

A backup holds the database. Copy the `eghodo_data` folder too.

## When something is wrong

- **It stops with a MongoDB error**: check the name and password in `.env`, and that your internet
  address is allowed in Atlas under **Network Access**. It changes when you change networks.
- **A drawing is refused**: the walls must be lines on a layer with "wall" in its name. The message on
  the page says what was missing.
- **"The scan could not be matched to the drawing"**: under **Site scans**, give two or more matching points and check again.
  This is not paid for twice.
- **The offline AI is not ready**: Settings says what is missing. Download the model in Iwenna first.

## The code

```
eghodo_back/       Flask
  worker.py        the slow work: reading, building, checking, films, emails
  app/readers/     one file for each kind of drawing or scan, each a Reader_base subclass
  app/services/    the 3D house, the light, the scan check, the AI, payments, reports
  app/models/      one file per MongoDB collection
  app/routes/      the API
  app/utils/       small functions with no database or network
  bruno/           the API as a Bruno collection
  samples/         makes the test house
eghodo_front/      React and three.js
  src/viewer/      the 3D views and the film
```

`python main.py` starts both the website and the worker. Work waits in MongoDB, so nothing is lost
when the computer restarts, and no Redis is needed.

To change the code, start `python main.py` in `eghodo_back` and `npm run dev` in `eghodo_front`. The
tests need a MongoDB on your computer, and use their own temporary database:

```powershell
cd eghodo_back
venv\Scripts\python -m pip install -r requirements-dev.txt
venv\Scripts\python -m pytest
cd ..\eghodo_front
npm ci
npm test
```
