# IT & Security Policy

These rules keep our customers' data and our own systems safe. They apply to everyone who works with Brightwater Labs, including contractors. Questions go to #it-help; security incidents go to #security-incidents.

## Accounts and Passwords

### Password Manager

Every employee gets a company password manager account on their first day. Store all work passwords in it, and use it to generate passwords. Passwords must be at least 16 characters long and must not be reused across services.

### Multi-Factor Authentication

Multi-factor authentication (MFA) is required on every company account. Use the authenticator app or a hardware security key; SMS codes are not allowed. Engineers with production access must use a hardware security key, which IT ships to new hires before their start date.

### Lost Security Key

If you lose your security key, post in #it-help right away. IT will disable the lost key, give you temporary access codes for 48 hours and ship you a replacement.

## Devices

### Company Laptops

Everyone receives a company laptop, a MacBook Pro by default, or a Linux laptop for engineers who ask for one. Laptops are replaced every three years. Full-disk encryption, automatic screen lock after 5 minutes, and the endpoint security agent must stay enabled at all times.

### Personal Devices

You may read email and Slack on a personal phone if it has a passcode, current OS updates and the company device-management profile installed. Customer data must never be stored on personal devices.

### Lost or Stolen Devices

Report a lost or stolen laptop or phone in #security-incidents within one hour of noticing. IT can lock and wipe the device remotely.

## Data Handling

### Data Classification

We classify data as Public, Internal, Confidential or Restricted. Customer data is always Restricted. Restricted data may only be stored in approved systems (the production database, the data warehouse and the customer support tool) and must never be pasted into chat tools, personal notes or AI tools that are not approved by Security.

### Approved AI Tools

Only AI tools on the approved list in the IT portal may be used with Internal or Confidential data. No AI tool may be used with Restricted data unless Security has signed off on that specific use.

### Sharing Files Externally

Share files with people outside the company only through the company drive, with link expiry set to 30 days or less. Never send Confidential or Restricted files as email attachments.

## Reporting Incidents

### What Counts as an Incident

A security incident is anything that might expose company or customer data: a phishing email you clicked, a lost device, a password typed into the wrong site, or unexpected access to a system.

### How to Report

Post in #security-incidents or email security@brightwater.example straight away, even if you are not sure. The on-call security engineer responds within 15 minutes during business hours and within one hour at other times. You will never be blamed for reporting a mistake quickly.

### Phishing

Forward suspicious emails to phishing@brightwater.example and then delete them. Do not click links or open attachments in an email you are unsure about.
