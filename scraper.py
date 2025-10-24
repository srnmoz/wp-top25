import requests
from bs4 import BeautifulSoup
import time
import csv
import os
import datetime
import logging
import random
from typing import List, Optional, Tuple, Dict
from dataclasses import dataclass

# --- Config ---
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
}
TIMEOUT = 10
DELAY_BETWEEN_REQUESTS = 1    # 1 second
DELAY_BETWEEN_DOMAINS = 2     # 2 seconds
DELAY_BETWEEN_KEYWORDS = 1    # 1 second
MAX_PAGES = 5
TOP_RESULTS_LIMIT = 5

# Rate limiting tracking
request_count = 0
last_request_time = 0

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def rate_limit_delay():
    """Adds random delay to avoid detection."""
    global request_count, last_request_time
    
    # Add jitter to delays
    jitter = random.uniform(0.5, 1.5)
    time.sleep(DELAY_BETWEEN_REQUESTS * jitter)
    
    request_count += 1
    last_request_time = time.time()
    
    # Log every 10 requests
    if request_count % 10 == 0:
        logger.info(f"Made {request_count} requests so far")

@dataclass
class ScrapingResult:
    """Data class to hold scraping results."""
    keyword: str
    domain: str
    top_plugins: List[str]
    target_page: Optional[int]
    target_position: Optional[int]
    success: bool   

def read_keywords_from_csv(filename: str) -> List[str]:
    """Reads keywords from CSV file with one keyword per line."""
    try:
        if not os.path.exists(filename):
            logger.error(f"File not found: {filename}")
            return []
        
        keywords = []
        with open(filename, mode="r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                if line:  # Skip empty lines
                    keywords.append(line)
        
        logger.info(f"Loaded {len(keywords)} keywords from {filename}")
        return keywords
            
    except Exception as e:
        logger.error(f"Error reading keywords from {filename}: {e}")
        return []

def read_domains_from_csv(filename: str) -> Dict[str, str]:
    """Reads domains from CSV file with format: country,url"""
    try:
        if not os.path.exists(filename):
            logger.error(f"File not found: {filename}")
            return {}
        
        domains = {}
        with open(filename, mode="r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                if line and ',' in line:
                    parts = line.split(',', 1)  # Split on first comma only
                    if len(parts) == 2:
                        country, url = parts[0].strip(), parts[1].strip()
                        # Add /plugins/search to the URL
                        if not url.endswith('/'):
                            url += '/'
                        url += 'plugins/search/'
                        domains[country] = url
        
        logger.info(f"Loaded {len(domains)} domains from {filename}")
        return domains
            
    except Exception as e:
        logger.error(f"Error reading domains from {filename}: {e}")
        return {}

def make_request(url: str) -> Optional[BeautifulSoup]:
    """Makes HTTP request with proper error handling."""
    try:
        response = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
        return BeautifulSoup(response.content, 'html.parser')
    except requests.RequestException as e:
        logger.error(f"Request failed for {url}: {e}")
        return None
    except Exception as e:
        logger.error(f"Unexpected error for {url}: {e}")
        return None

def scrape_plugins(keyword: str, target: str, base_url: str) -> ScrapingResult:
    """Scrapes WordPress plugins with improved performance and error handling."""
    keyword_encoded = keyword.replace(" ", "+")
    top_plugins = []
    absolute_position = 1
    position_found = None
    page_found = None

    # Step 1: Always get top 5 from page 1
    url = f"{base_url}{keyword_encoded}"
    rate_limit_delay()  # Add rate limiting
    soup = make_request(url)
    
    if soup:
        results = soup.select('ul.wp-block-post-template > li')
        for i, li in enumerate(results, start=1):
            a_tag = li.select_one('h3.entry-title a')
            if not a_tag:
                continue
                
            title = a_tag.text.strip()
            if not title:
                continue

            # Collect top 5 results from first page (always)
            if len(top_plugins) < TOP_RESULTS_LIMIT:
                top_plugins.append(title)

            # Check for target on page 1
            if title == target:
                position_found = absolute_position
                page_found = 1
                # Don't break - continue to get all top 5
            
            absolute_position += 1

    # Step 2: If target not found on page 1, search subsequent pages only for target
    if position_found is None:
        logger.info(f"Target not found on page 1, for {keyword}, searching subsequent pages...")
        
        for page in range(2, MAX_PAGES + 1):
            url = f"{base_url}{keyword_encoded}/page/{page}"
            logger.info(f"Searching for target on page {page}: {url}")
            rate_limit_delay()  # Add rate limiting

            soup = make_request(url)
            if not soup:
                logger.warning(f"Failed to scrape page {page}")
                break

            results = soup.select('ul.wp-block-post-template > li')
            if not results:
                logger.info(f"No results found on page {page}, stopping")
                break

            # Process results - only looking for target
            for i, li in enumerate(results, start=1):
                a_tag = li.select_one('h3.entry-title a')
                if not a_tag:
                    continue
                    
                title = a_tag.text.strip()
                if not title:
                    continue

                # Check for target
                if title == target:
                    position_found = absolute_position
                    page_found = page
                    break
                
                absolute_position += 1
            
            # Break if target found
            if position_found is not None:
                break

    # Pad top_plugins to exactly 5 items
    while len(top_plugins) < TOP_RESULTS_LIMIT:
        top_plugins.append("")

    return ScrapingResult(
        keyword=keyword,
        domain=base_url,
        top_plugins=top_plugins,
        target_page=page_found,
        target_position=position_found,
        success=True
    )

def create_dated_folder() -> str:
    """Creates a folder with today's date."""
    folder_name = datetime.date.today().strftime("%Y-%m-%d")
    os.makedirs(folder_name, exist_ok=True)
    logger.info(f"Created folder: {folder_name}")
    return folder_name

def save_summary_to_csv(results: List[ScrapingResult], folder_path: str, filename: str = "summary.csv"):
    """Saves all keyword result rows to a summary CSV with better formatting."""
    columns = ["keyword", "domain", "1", "2", "3", "4", "5", "target_page", "target_position", "success"]
    
    rows = []
    for result in results:
        row = [
            result.keyword,
            result.domain,
            *result.top_plugins,
            result.target_page if result.target_page is not None else "Not Found",
            result.target_position if result.target_position is not None else "Not Found",
            "✅" if result.success else "❌"
        ]
        rows.append(row)
    
    filepath = os.path.join(folder_path, filename)
    with open(filepath, 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(columns)
        writer.writerows(rows)
    logger.info(f"Summary saved to: {filepath}")
    
    # Print summary statistics
    successful_scrapes = sum(1 for r in results if r.success)
    targets_found = sum(1 for r in results if r.target_position is not None)
    logger.info(f"📊 Summary: {successful_scrapes}/{len(results)} successful scrapes, {targets_found} targets found")

def main():
    """Main execution function with better error handling."""
    target_plugin = "CookieYes – Cookie Banner for Cookie Consent (Easy to setup GDPR/CCPA Compliant Cookie Notice)"
    
    # Load keywords and domains
    keywords = read_keywords_from_csv("keyword_list.csv")
    domains = read_domains_from_csv("domains_list.csv")
    
    if not keywords:
        logger.error("No keywords loaded. Exiting.")
        return
    
    if not domains:
        logger.error("No domains loaded. Exiting.")
        return
    
    # Create output folder
    folder = create_dated_folder()
    
    # Scrape all keywords across all domains
    results = []
    total_combinations = len(keywords) * len(domains)
    current_combination = 0
    
    for domain_name, base_url in domains.items():
        logger.info(f"Processing domain: {domain_name} ({base_url})")
        time.sleep(DELAY_BETWEEN_DOMAINS) # Delay between domains
        
        for keyword in keywords:
            logger.info(f"Processing keyword: {keyword}")
            current_combination += 1

            time.sleep(DELAY_BETWEEN_KEYWORDS) # Delay between keywords on the same domain
            
            result = scrape_plugins(keyword, target_plugin, base_url)
            results.append(result)
    
    # Save results
    save_summary_to_csv(results, folder)

if __name__ == "__main__":
    main()
