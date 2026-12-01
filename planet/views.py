from django.urls import reverse
from django.http import HttpResponseRedirect
from django.shortcuts import render, get_object_or_404, redirect

from planet.models import Blog, Feed, Author, Post
from planet.forms import SearchForm


def index(request):
    posts = Post.objects.with_relations()
    return render(request, "planet/posts/list.html", {"posts": posts})


def blog_list(request, query=None):
    if query is None:
        blogs_list = Blog.objects.published()
    else:
        blogs_list = Blog.objects.search(query)

    blogs_list = blogs_list.prefetch_related("feed_set")

    return render(request, "planet/blogs/list.html", {"blogs_list": blogs_list})


def blog_detail(request, blog_id, slug=None):
    blog = get_object_or_404(Blog, pk=blog_id)

    if slug is None:
        return redirect(blog, permanent=True)

    posts = Post.objects.for_blog(blog).with_relations()

    return render(request, "planet/blogs/detail.html", {"blog": blog, "posts": posts})


def feed_list(request, query=None):
    if query is None:
        feed_list = Feed.objects.published().select_related("blog")
    else:
        feed_list = Feed.objects.search(query)

    return render(request, "planet/feeds/list.html", {"feeds_list": feed_list})


def feed_detail(request, feed_id, tag=None, slug=None):
    feed = get_object_or_404(Feed.objects.select_related("blog"), pk=feed_id)

    if not slug:
        return redirect(feed, permanent=True)

    posts = Post.objects.for_feed(feed).with_relations()

    return render(request, "planet/feeds/detail.html", {"feed": feed, "posts": posts})


def author_list(request, query=None):
    if query is not None:
        authors = Author.objects.search(query)
    else:
        authors = Author.objects.all()

    # Warm the post -> feed -> blog chain so blogs_for_author() can collect
    # each author's blogs without issuing a query per author.
    authors = authors.prefetch_related("post_set__feed__blog")

    return render(request, "planet/authors/list.html", {"authors_list": authors})


def author_detail(request, author_id, tag=None, slug=None):
    author = get_object_or_404(Author, pk=author_id)

    if not slug:
        return redirect(author, permanent=True)

    posts = Post.objects.for_author(author).with_relations()

    return render(request, "planet/authors/detail.html", {"author": author, "posts": posts})


def post_list(request, query=None):
    if query is None:
        posts = Post.objects
    else:
        posts = Post.objects.search(query)

    return render(
        request,
        "planet/posts/list.html",
        {"posts": posts.with_relations()},
    )


def post_detail(request, post_id, slug=None):
    post = get_object_or_404(Post.objects.with_relations(), pk=post_id)

    if not slug:
        return redirect(post, permanent=True)

    return render(request, "planet/posts/detail.html", {"post": post})


def search(request):
    if request.method == "GET":
        search_form = SearchForm(request.GET)

        if search_form.is_valid():
            query = search_form.cleaned_data["q"]
            search_what = search_form.cleaned_data["w"]

            if search_what == "posts":
                return post_list(request, query)

            elif search_what == "blogs":
                return blog_list(request, query)

            elif search_what == "feeds":
                return feed_list(request, query)

            elif search_what == "authors":
                return author_list(request, query)

    return HttpResponseRedirect(reverse("planet:post-list"))
