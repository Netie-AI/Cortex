## What it is

Netie is a program that a small company runs for itself, on its own server or laptop. It brings scattered files together, keeps
customers, deals and tasks, answers questions about the business from the loaded data, and has helpers that prepare work. A person
says yes before anything leaves the company or changes on a computer.

## How it works

1. **Bringing data in.** Files are read by fixed rules, not by a model: the heading row, dates, amounts, repeated rows, totals. Rows that
   are left out are counted and shown. A date that can be read two ways is asked about.
2. **Answering.** A question goes to DMS, which holds the tables and what each column means. A model writes the query. The query runs under
   rules that say which tables may be read, and the answer carries where it comes from. When there is no sound answer, it says so.
3. **Helpers.** A helper is an AI model with a job and a short list of tools. It prepares drafts. Email is only ever a draft. Desktop control
   shows each step and waits for a yes, and Cortex is asked before each action.
4. **A record of what happened.** Each action is a line in Activity: who, what, when and the result, never the words of a message.
   The list grows and refuses changes. With a Cortex ledger connected, it can also be compared with that.
5. **One copy, one company.** Data is kept apart by running a separate copy for each company, because one program always shares something.

## Looking after it

- Care shows in plain words what works and what does not.
- A fault is kept as its type, place, count and times. The words of the error are thrown away, because they can hold customer data and no
  filter can be trusted to find it. A file or class name is kept only when it belongs to a loaded part of the program.
- Our engineer's assistant can look through a door that carries no customer data. The company's own assistant can read data through
  another one. Each has a random code of 256 bits that is kept only as a hash, ends by itself, and is checked at every call and
  again before the answer leaves.
- An outside assistant can propose a fix. No code applies a proposal.

What leaves the company: the questions and the pieces of data that helpers need go to the AI model the company chose. Through the
data door, what is asked for goes to the AI company behind the company's own assistant. With a model on the company's own computer,
the first of these stays inside.
