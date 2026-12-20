import gmailLogo from '../assets/connectors/gmail.svg'
import gcalendarLogo from '../assets/connectors/google-calendar.svg'
import gdriveLogo from '../assets/connectors/google-drive.svg'
import outlookLogo from '../assets/connectors/outlook-mail.png'
import slackLogo from '../assets/connectors/slack.svg'
import githubLogo from '../assets/connectors/github.svg'
import notionLogo from '../assets/connectors/notion.svg'
import spotifyLogo from '../assets/connectors/spotify.svg'
import dropboxLogo from '../assets/connectors/dropbox.svg'
import figmaLogo from '../assets/connectors/figma.svg'
import trelloLogo from '../assets/connectors/trello.svg'
import discordLogo from '../assets/connectors/discord.svg'
import linearLogo from '../assets/connectors/linear.png'
import airtableLogo from '../assets/connectors/airtable.svg'
import stripeLogo from '../assets/connectors/stripe.png'
import shopifyLogo from '../assets/connectors/shopify.svg'
import unityLogo from '../assets/connectors/unity.svg'
import canvaLogo from '../assets/connectors/canva.png'
import firecrawlLogo from '../assets/connectors/firecrawl.png'
import huggingfaceLogo from '../assets/connectors/huggingface.png'
import vercelLogo from '../assets/connectors/vercel.png'
import zapierLogo from '../assets/connectors/zapier.png'

interface ConnectorMeta {
  id: string
  description: string
  logo: string
  /** Badge colour for logos drawn for a dark background */
  bgColor?: string
  invertIcon?: boolean
}

const CONNECTOR_META_LIST: ConnectorMeta[] = [
  { id: 'gmail', description: 'Search, write and manage your email.', logo: gmailLogo },
  {
    id: 'gcalendar',
    description: 'See your schedule, find free time and manage events.',
    logo: gcalendarLogo
  },
  {
    id: 'gdrive',
    description: 'Find and read your files, and create new ones.',
    logo: gdriveLogo
  },
  {
    id: 'outlook',
    description: 'Search your emails, calendar, and contacts via Microsoft Outlook.',
    logo: outlookLogo
  },
  {
    id: 'slack',
    description: 'Search and post messages across your Slack workspace channels.',
    logo: slackLogo
  },
  {
    id: 'github',
    description: 'Work with repositories, issues, pull requests and code.',
    logo: githubLogo,
    bgColor: '#1b1f23',
    invertIcon: true
  },
  {
    id: 'notion',
    description: 'Find, read and write pages and databases.',
    logo: notionLogo
  },
  {
    id: 'spotify',
    description: 'Control playback, find tracks and manage your playlists.',
    logo: spotifyLogo
  },
  {
    id: 'dropbox',
    description: 'Access and search files and folders in your Dropbox account.',
    logo: dropboxLogo
  },
  {
    id: 'figma',
    description: 'Access, inspect, and export your Figma design files and components.',
    logo: figmaLogo
  },
  {
    id: 'trello',
    description: 'Manage boards, lists, cards, and workflows in Trello.',
    logo: trelloLogo
  },
  {
    id: 'discord',
    description: 'Send messages, read channels, and manage Discord servers.',
    logo: discordLogo
  },
  {
    id: 'linear',
    description: 'Find, create and update issues and projects.',
    logo: linearLogo
  },
  {
    id: 'airtable',
    description: 'Query, filter, and update records across your Airtable bases.',
    logo: airtableLogo
  },
  {
    id: 'stripe',
    description: 'Access payments, customers, invoices, and billing data.',
    logo: stripeLogo
  },
  {
    id: 'shopify',
    description: 'Manage your Shopify store, products, orders, and customers.',
    logo: shopifyLogo
  },
  {
    id: 'unity',
    description: 'Access Unity project settings, docs, and asset pipeline tools.',
    logo: unityLogo,
    bgColor: '#222222',
    invertIcon: true
  },
  {
    id: 'canva',
    description: 'Create and edit designs, presentations, and graphics with Canva.',
    logo: canvaLogo
  },
  {
    id: 'firecrawl',
    description: 'Scrape, crawl, and extract structured data from any website.',
    logo: firecrawlLogo,
    bgColor: '#111111'
  },
  {
    id: 'huggingface',
    description: 'Access models, datasets, and spaces from the Hugging Face Hub.',
    logo: huggingfaceLogo
  },
  {
    id: 'vercel',
    description: 'Deploy, manage, and monitor your Vercel projects and serverless functions.',
    logo: vercelLogo,
    bgColor: '#000000',
    invertIcon: true
  },
  {
    id: 'zapier',
    description: 'Trigger and manage automated workflows across thousands of connected apps.',
    logo: zapierLogo
  }
]

/** Logo and description for the connectors the backend lists. */
export const CONNECTOR_META: Record<string, ConnectorMeta | undefined> = Object.fromEntries(
  CONNECTOR_META_LIST.map((m) => [m.id, m])
)
