from abc import ABC, abstractmethod
from backend.app.db.models import PublishedArticle

class Publisher(ABC):
    @abstractmethod
    def publish(self, article: PublishedArticle) -> str:
        """Publishes the article and returns the published URL."""
        pass

class WebsitePublisher(Publisher):
    def publish(self, article: PublishedArticle) -> str:
        """Publishes the article to the public blog site and returns the live reader URL."""
        print(f"WebsitePublisher: Article '{article.title}' published successfully.")
        return f"/blog.html?slug={article.slug}"

